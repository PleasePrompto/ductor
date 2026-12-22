"""Private Claude CLI profiles and the operator-only Telegram selector."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import CallbackQuery, Message
from pydantic import ValidationError

from ductor_bot.cli.auth import AuthResult, AuthStatus, check_claude_auth
from ductor_bot.cli.base import CLIConfig
from ductor_bot.cli.executor import build_subprocess_env
from ductor_bot.cli.param_resolver import resolve_cli_config
from ductor_bot.config import AgentConfig
from ductor_bot.cron.execution import build_cmd, execute_one_shot
from ductor_bot.messenger.telegram.accounts import AccountMiddleware
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.workspace.paths import DuctorPaths

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires POSIX ownership checks")


@pytest.fixture
def config(tmp_path: Path) -> AgentConfig:
    accounts = {"home": str(tmp_path / "home"), "work": str(tmp_path / "work")}
    for path in accounts.values():
        Path(path).mkdir(mode=0o700)
    return AgentConfig(
        allowed_user_ids=[1, 2],
        telegram_operator_ids=[1, 2],
        claude_accounts=accounts,
        claude_account="home",
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"claude_account": "unknown"},
        {"claude_accounts": {"../../files": "/"}},
        {"docker": {"enabled": True}},
        {"telegram_operator_ids": []},
        {"claude_accounts": {}},
    ],
)
def test_invalid_config_rejected(config: AgentConfig, extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AgentConfig.model_validate({**config.model_dump(), **extra})


def test_launch_fails_closed_if_profile_is_swapped_or_exposed(
    config: AgentConfig, tmp_path: Path
) -> None:
    profile = tmp_path / "home"
    cli = CLIConfig(working_dir=tmp_path, claude_account_dir=config.claude_account_dir)
    profile.chmod(0o755)
    with pytest.raises(ValueError, match="private POSIX directory"):
        build_subprocess_env(cli)
    profile.rmdir()
    profile.symlink_to(tmp_path / "work")
    with pytest.raises(ValueError, match="private POSIX directory"):
        build_subprocess_env(cli)


def test_only_claude_gets_selected_profile(config: AgentConfig, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("ANTHROPIC_AUTH_TOKEN=wrong\nCLAUDE_CODE_USE_BEDROCK=1")
    env = {"ANTHROPIC_API_KEY": "wrong", "CLAUDE_CONFIG_DIR": "other", "PATH": "/bin"}
    cli = CLIConfig(working_dir=tmp_path, claude_account_dir=config.claude_account_dir)
    child = build_subprocess_env(cli, base_env=env)
    assert child["CLAUDE_CONFIG_DIR"] == config.claude_accounts["home"]
    assert child["PATH"] == "/bin"
    assert {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK"}.isdisjoint(
        child
    )
    codex = CLIConfig(working_dir=tmp_path, provider="codex")
    assert build_subprocess_env(codex, base_env=env)["ANTHROPIC_API_KEY"] == "wrong"


def test_probe_requires_verified_oauth(
    config: AgentConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "other")
    with patch("ductor_bot.cli.auth.subprocess.run") as probe:
        for response in ('{"loggedIn":true}', "[]", "invalid"):
            probe.return_value.stdout = response
            assert not check_claude_auth(config.claude_account_dir).is_authenticated
        probe.return_value.stdout = '{"loggedIn":true,"authMethod":"claude.ai"}'
        probe.return_value.returncode = 0
        assert check_claude_auth(config.claude_account_dir).is_authenticated
        env = probe.call_args.kwargs["env"]
        assert env["CLAUDE_CONFIG_DIR"] == config.claude_account_dir
        assert "ANTHROPIC_API_KEY" not in env


async def test_cron_launch_uses_selected_profile(config: AgentConfig, tmp_path: Path) -> None:
    with patch("ductor_bot.cron.execution.which", return_value="/usr/bin/claude"):
        command = build_cmd(resolve_cli_config(config, None), "test")
    assert command is not None
    command.env_overrides["CLAUDE_CODE_OAUTH_TOKEN"] = "other"
    with patch("asyncio.create_subprocess_exec") as spawn:
        spawn.return_value.communicate.return_value = (b'{"result":"ok"}', b"")
        spawn.return_value.returncode = 0
        await execute_one_shot(
            command, cwd=tmp_path, provider="claude", timeout_seconds=2, timeout_label="test"
        )
    env = spawn.call_args.kwargs["env"]
    assert env["CLAUDE_CONFIG_DIR"] == config.claude_account_dir
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env


async def test_switch_persists_only_after_success(config: AgentConfig, tmp_path: Path) -> None:
    paths = DuctorPaths(tmp_path)
    orch = Orchestrator(config, paths)
    with patch("ductor_bot.cli.auth.check_all_auth") as probe:
        assert not await orch.switch_claude_account("unknown")
        probe.assert_not_called()
        probe.return_value = {"claude": AuthResult("claude", AuthStatus.INSTALLED)}
        assert not await orch.switch_claude_account("work")
        probe.return_value = {"claude": AuthResult("claude", AuthStatus.AUTHENTICATED)}
        with pytest.raises(FileNotFoundError):
            await orch.switch_claude_account("work")
        assert config.claude_account == "home"
        assert orch.cli_service._config.claude_account_dir == config.claude_accounts["home"]
        paths.config_dir.mkdir(exist_ok=True)
        paths.config_path.write_text('{"model":"opus"}')
        assert await orch.switch_claude_account("work")
        assert json.loads(paths.config_path.read_text()) == {
            "claude_account": "work",
            "model": "opus",
        }
        assert config.claude_account == "work"
        assert orch.cli_service._config.claude_account_dir == config.claude_accounts["work"]


async def test_private_actor_only_and_single_use_callback(config: AgentConfig) -> None:
    switch = AsyncMock(return_value=True)
    handler = AsyncMock()
    middleware = AccountMiddleware(config, "main", switch)
    message = MagicMock(spec=Message, from_user=MagicMock(), chat=MagicMock())
    message.from_user.id = 1
    message.from_user.is_bot = False
    message.sender_chat = None
    message.chat.id = 1
    message.chat.type = "supergroup"
    message.text = "/account"
    message.answer = AsyncMock()
    await middleware(handler, message, {})
    message.answer.assert_not_awaited()
    message.chat.type = "private"
    message.answer.return_value.message_id = 77
    await middleware(handler, message, {})
    button = message.answer.call_args.kwargs["reply_markup"].inline_keyboard[0][0]
    assert len(button.callback_data.encode()) <= 64
    query = MagicMock(spec=CallbackQuery, from_user=MagicMock())
    query.message = message
    query.data = button.callback_data
    query.answer = AsyncMock()
    query.message.edit_text = AsyncMock()
    query.message.message_id = 77
    query.from_user.is_bot = False
    query.from_user.id = 2
    await middleware(handler, query, {})
    switch.assert_not_awaited()
    query.from_user.id = 1
    query.from_user.is_bot = True
    await middleware(handler, query, {})
    query.from_user.is_bot = False
    message.sender_chat = MagicMock()
    await middleware(handler, query, {})
    switch.assert_not_awaited()
    message.sender_chat = None
    await middleware(handler, query, {})
    await middleware(handler, query, {})
    switch.assert_awaited_once_with("work")
    handler.assert_not_called()
