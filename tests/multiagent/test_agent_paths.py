"""Names from the registry, interactive CLI and agent tools must stay in the agent home."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from ductor_bot.cli_commands.agents import validate_agent_name
from ductor_bot.config import AgentConfig
from ductor_bot.multiagent.models import SubAgentConfig, merge_sub_agent_config
from ductor_bot.multiagent.registry import AgentRegistry

_TOOL = (
    Path(__file__).parents[2]
    / "ductor_bot/_home_defaults/workspace/tools/agent_tools/create_agent.py"
)


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../worker",
        "/root",
        "nested/name",
        r"..\worker",
        r"C:\agent",
        r"\\server\share",
        "C:relative",
        "nUl.txt",
        "COM1",
        "trailing.",
        "line\nbreak",
        "null\x00byte",
    ],
)
def test_rejects_nonportable_directory_names(name: str) -> None:
    with pytest.raises(ValidationError):
        SubAgentConfig(name=name)
    assert validate_agent_name(name, []) is None


@pytest.mark.parametrize("name", ["QA_worker", "review-2.0", "bot helper", "测试", "äöß"])
def test_accepts_existing_directory_names(name: str) -> None:
    assert SubAgentConfig(name=name).name == name
    assert validate_agent_name(name, []) == name.lower()


def test_bad_entry_does_not_log_credentials_or_block_other_agents(tmp_path, caplog) -> None:
    registry = tmp_path / "agents.json"
    registry.write_text(
        json.dumps(
            [
                {"name": "../worker", "telegram_token": "private-token"},
                {"telegram_token": "private-token"},
                {"name": "safe"},
            ]
        ),
        encoding="utf-8",
    )
    assert [agent.name for agent in AgentRegistry(registry).load()] == ["safe"]
    assert "private-token" not in caplog.text


@pytest.mark.parametrize(
    "part", ["agents", "agents/worker", "agents/worker/workspace", "agents/worker/config"]
)
def test_rejects_redirected_agent_home(tmp_path: Path, part: str) -> None:
    target = tmp_path / "other"
    target.mkdir()
    link = tmp_path / part
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target, target_is_directory=True)
    home = tmp_path / "agents" / "worker"
    assert validate_agent_name("worker", [], home=tmp_path) is None
    with pytest.raises(ValueError, match="agent home"):
        merge_sub_agent_config(AgentConfig(), SubAgentConfig(name="worker"), home)


def _create(home: Path, name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(_TOOL),
            "--name",
            name,
            "--token",
            "private-token",
            "--users",
            "1",
            "--description",
            "Hello",
        ],
        env={"DUCTOR_HOME": str(home), "HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )


def test_standalone_tool_rejects_traversal_before_writing(tmp_path: Path) -> None:
    result = _create(tmp_path, "../elsewhere")
    assert result.returncode != 0
    assert not (tmp_path / "agents.json").exists()
    assert not (tmp_path / "elsewhere").exists()


def test_standalone_tool_cannot_follow_notification_link(tmp_path: Path) -> None:
    target = tmp_path / "important"
    target.write_text("unchanged", encoding="utf-8")
    workspace = tmp_path / "agents/worker/workspace"
    workspace.mkdir(parents=True)
    (workspace / "JOIN_NOTIFICATION.md").symlink_to(target)
    result = _create(tmp_path, "worker")
    assert result.returncode != 0
    assert target.read_text(encoding="utf-8") == "unchanged"
    assert not (tmp_path / "agents.json").exists()


def test_standalone_tool_creates_agent_under_main_home(tmp_path: Path) -> None:
    home = tmp_path / "main"
    (home / "config").mkdir(parents=True)
    sub = home / "agents/worker"
    sub.mkdir(parents=True)
    result = _create(sub, "new-bot")
    assert result.returncode == 0, result.stderr
    assert "private-" not in result.stdout
    assert AgentRegistry(home / "agents.json").load()[0].name == "new-bot"
    note = home / "agents/new-bot/workspace/JOIN_NOTIFICATION.md"
    assert note.read_text(encoding="utf-8") == "Hello\n"


def test_standalone_tool_preserves_invalid_registry(tmp_path: Path) -> None:
    registry = tmp_path / "agents.json"
    registry.write_text("[", encoding="utf-8")
    result = _create(tmp_path, "worker")
    assert result.returncode != 0
    assert registry.read_text(encoding="utf-8") == "["


def test_standalone_tools_keep_registry_private(tmp_path: Path) -> None:
    assert _create(tmp_path, "worker").returncode == 0
    registry = tmp_path / "agents.json"
    if sys.platform != "win32":
        assert registry.stat().st_mode & 0o077 == 0
    for cmd in (["list_agents.py"], ["remove_agent.py", "worker"]):
        result = subprocess.run(
            [sys.executable, str(_TOOL.with_name(cmd[0])), *cmd[1:]],
            env={"DUCTOR_HOME": str(tmp_path), "HOME": str(tmp_path)},
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        assert "worker" in result.stdout
        assert "private-" not in result.stdout
    assert json.loads(registry.read_text(encoding="utf-8")) == []
