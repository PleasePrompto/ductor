"""Offline Oh My Pi protocol tests with an isolated, actually executed CLI stub."""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest
from pydantic import ValidationError

from ductor_bot.cli.auth import AuthStatus, check_omp_auth, provider_available
from ductor_bot.cli.base import CLIConfig
from ductor_bot.cli.factory import create_cli
from ductor_bot.cli.omp_provider import omp_command, parse_omp_result
from ductor_bot.cli.param_resolver import TaskOverrides, resolve_cli_config
from ductor_bot.cli.process_registry import ProcessRegistry
from ductor_bot.cli.service import CLIService, CLIServiceConfig
from ductor_bot.cli.types import AgentRequest
from ductor_bot.config import AgentConfig, ModelRegistry
from ductor_bot.cron.execution import build_cmd, execute_one_shot
from ductor_bot.errors import DuctorError
from ductor_bot.orchestrator.providers import ProviderManager

_ALIAS = "omp-lab"
_MODEL = "lab/model-1"
_MODELS = {_ALIAS: _MODEL}
_STUB = """
import json
import sys
import time
from pathlib import Path

args = sys.argv[1:]
prompt = sys.stdin.read()
with Path("calls.jsonl").open("a") as out:
    print(json.dumps({"args":args, "prompt": prompt}), file=out)
flag = "--resume" if "--resume" in args else "--session-id"
session = args[args.index(flag) + 1]
print(json.dumps({"type":"session", "id": session}))
if prompt == "wait":
    time.sleep(1)
if prompt == "malformed":
    print("PRIVATE STDOUT")
    sys.exit(0)
old = {"role":"assistant", "stopReason":"stop", "content":[{"type":"text","text":"old private reply"}]}
print(json.dumps({"type":"agent_end","isTerminal":False, "messages":[old]}))
if prompt == "paused":
    sys.exit(0)
new = {"role":"assistant", "stopReason":"error" if prompt=="failed" else "stop",
       "content":[{"type":"thinking","text":"PRIVATE THOUGHTS"},{"type":"text","text":"new "},{"type":"text","text":"answer"}],
       "usage":{"input":5,"output":8,"cost":{"total":0.001}}}
print(json.dumps({"type":"agent_end", "isTerminal":True, "messages":[old,new]}))
print("PRIVATE STDERR", file=sys.stderr)
sys.exit(1 if prompt=="exit" else 0)
"""


@pytest.fixture
def omp(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("CLI stub uses POSIX executable permissions")
    script = tmp_path / "omp"
    script.write_text(f"#!/usr/bin/env python3\n{_STUB}")
    script.chmod(0o700)
    for name in ("HOME", "USERPROFILE", "DUCTOR_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv(
        "PATH", os.pathsep.join((str(tmp_path), str(Path(sys.executable).parent), os.defpath))
    )
    return CLIService(
        config=CLIServiceConfig(
            working_dir=str(tmp_path),
            default_model=_ALIAS,
            provider="omp",
            permission_mode="bypassPermissions",
            max_turns=None,
            max_budget_usd=None,
            omp_models=tuple(_MODELS.items()),
        ),
        models=ModelRegistry(),
        available_providers=frozenset({"omp"}),
        process_registry=ProcessRegistry(),
    )


def calls(path: Path) -> list[dict]:
    return [json.loads(line) for line in (path / "calls.jsonl").read_text().splitlines()]


async def test_real_process_uses_stdin_and_a_unique_verified_session(omp, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    prompt = "--resume wrong-session\nPRIVATE PROMPT"
    response = await omp.execute(
        AgentRequest(prompt=prompt, append_system_prompt="PRIVATE CONTEXT")
    )
    assert response.result == "new answer"
    assert not response.is_error
    assert response.total_tokens == 13
    assert response.cost_usd == 0.001
    assert UUID(response.session_id)
    again = await omp.execute_streaming(
        AgentRequest(prompt="next", resume_session=response.session_id)
    )
    fresh = await omp.execute(AgentRequest(prompt="new"))
    assert again.result == "new answer"
    assert response.session_id == again.session_id != fresh.session_id
    first, second, _ = calls(tmp_path)
    assert first["prompt"] == "PRIVATE CONTEXT\n\n" + prompt
    assert "PRIVATE" not in repr(first["args"])
    assert "--no-tools" in first["args"]
    assert "--auto-approve" not in first["args"]
    assert "--no-extensions" in first["args"]
    assert first["args"][first["args"].index("--model") + 1] == _MODEL
    assert second["args"][second["args"].index("--resume") + 1] == response.session_id
    assert "PRIVATE" not in caplog.text


@pytest.mark.parametrize("prompt", ["failed", "paused", "malformed", "exit"])
async def test_bad_output_has_no_fallback_or_cross_turn_leak(omp, tmp_path, prompt):
    response = await omp.execute_streaming(AgentRequest(prompt=prompt))
    assert response.is_error
    assert response.session_id is None
    assert "Oh My Pi" in response.result
    assert "private" not in response.result.lower()
    assert "new answer" not in response.result
    assert len(calls(tmp_path)) == 1


async def test_timeout_and_unknown_alias_never_retry(omp, tmp_path):
    timed_out = await omp.execute_streaming(AgentRequest(prompt="wait", timeout_seconds=0.2))
    assert timed_out.timed_out
    for extra in (
        {"model_override": "omp-unknown"},
        {"resume_session": "../wrong"},
        {"continue_session": True},
    ):
        assert (await omp.execute(AgentRequest(prompt="must not run", **extra))).is_error
    assert len(calls(tmp_path)) == 1


@pytest.mark.usefixtures("omp")
async def test_omp_cron_uses_approved_alias_without_tools_and_redacts_errors(tmp_path):
    config = AgentConfig(provider="omp", model=_ALIAS, omp_models=_MODELS, omp_allow_tools=True)
    job = resolve_cli_config(config, None)
    for prompt in ("success", "failed", "exit"):
        command = build_cmd(job, prompt)
        assert command is not None
        assert command.stdin_input == prompt.encode()
        assert "--no-tools" in command.cmd
        result = await execute_one_shot(
            command, cwd=tmp_path, provider="omp", timeout_seconds=5, timeout_label="test"
        )
        assert not result.stderr
        assert not result.stdout
        assert (result.status == "success") == (prompt == "success")
        assert "private" not in result.result_text.lower()
    with pytest.raises(DuctorError):
        resolve_cli_config(
            config, None, task_overrides=TaskOverrides(cli_parameters=["--continue"])
        )


@pytest.mark.usefixtures("omp")
def test_omp_installation_is_not_proof_of_login_or_opt_in():
    result = check_omp_auth()
    assert result.status == AuthStatus.INSTALLED
    assert not result.is_authenticated
    assert not provider_available(AgentConfig(), "omp", result)
    config = AgentConfig(omp_models=_MODELS)
    assert provider_available(config, "omp", result)
    providers = ProviderManager(config)
    assert providers.resolve_session_directive("omp") == ("omp", _ALIAS)
    assert providers.resolve_session_directive(_ALIAS) == ("omp", _ALIAS)
    assert ModelRegistry.provider_for(_MODEL) == "opencode"
    assert ModelRegistry.provider_for("omp-cloud/model") == "opencode"


def test_invalid_config_and_forged_ids_fail_closed():
    for alias, selector in (
        ("normal", _MODEL),
        (_ALIAS, "--continue"),
        (_ALIAS, "vendor/../test"),
        (_ALIAS, "file:///tmp"),
    ):
        with pytest.raises(ValidationError):
            AgentConfig(omp_models={alias: selector})
    with pytest.raises(ValidationError):
        AgentConfig(provider="omp", model=_ALIAS)
    with pytest.raises(ValueError, match="UUID"):
        omp_command("omp", _MODEL, "medium", tools=False, resume="partial")
    result = parse_omp_result(b'{"type":"session","id":"other"}\n', 0, "expected")
    assert result.is_error


async def test_omp_docker_never_falls_back_to_host(tmp_path):
    cli = create_cli(
        CLIConfig(
            provider="omp",
            model=_MODEL,
            working_dir=str(tmp_path / "workspace"),
            docker_container="isolated",
        )
    )
    with patch("asyncio.create_subprocess_exec", side_effect=FileNotFoundError) as spawn:
        result = await cli.send("private")
    assert result.is_error
    assert spawn.call_count == 1
    cmd = spawn.call_args.args
    assert cmd[:3] == ("docker", "exec", "-i")
    assert "private" not in cmd
    assert "omp" in cmd


@pytest.mark.parametrize(
    ("enabled", "permission", "flag"),
    [
        (False, "bypassPermissions", "--no-tools"),
        (True, "plan", "--no-tools"),
        (True, "bypassPermissions", "--auto-approve"),
    ],
)
@pytest.mark.usefixtures("omp")
async def test_tools_require_both_permissions(tmp_path, enabled, permission, flag):
    cli = create_cli(
        CLIConfig(
            provider="omp",
            model=_MODEL,
            working_dir=str(tmp_path),
            omp_allow_tools=enabled,
            permission_mode=permission,
        )
    )
    response = await cli.send("hello")
    assert not response.is_error
    assert flag in calls(tmp_path)[0]["args"]
