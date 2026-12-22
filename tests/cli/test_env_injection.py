"""Tests for .env secret injection into subprocess and Docker environments."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from ductor_bot.cli.base import CLIConfig, docker_wrap
from ductor_bot.cli.codex_provider import CodexCLI
from ductor_bot.cli.executor import build_subprocess_env
from ductor_bot.infra.env_secrets import clear_cache, docker_env_file


def test_subprocess_env_merges_secrets(tmp_path: Path) -> None:
    """Secrets from .env are merged into the subprocess env dict."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    env_file = tmp_path / ".env"
    env_file.write_text("MY_SECRET=hunter2\n")

    config = CLIConfig(working_dir=str(workspace))
    clear_cache()
    env = build_subprocess_env(config)

    assert env is not None
    assert env["MY_SECRET"] == "hunter2"


def test_subprocess_env_does_not_override_existing(tmp_path: Path) -> None:
    """Existing environment variables must not be overridden by .env."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    env_file = tmp_path / ".env"
    env_file.write_text("PATH=/evil\n")

    config = CLIConfig(working_dir=str(workspace))
    clear_cache()
    env = build_subprocess_env(config)

    assert env is not None
    assert env["PATH"] != "/evil"


def test_nested_agent_drops_stale_routing(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("DUCTOR_TOPIC_ID=27\nDUCTOR_TASK_ID=stale\n")
    parent = {"DUCTOR_CHAT_ID": "56", "DUCTOR_PARENT_PROMPT": "old request"}
    config = CLIConfig(working_dir=str(tmp_path), process_label="ns:build")
    child = build_subprocess_env(config, base_env=parent)
    assert not parent.keys() & child.keys()
    assert "DUCTOR_TOPIC_ID" not in child
    assert "DUCTOR_TASK_ID" not in child
    with docker_env_file(tmp_path / ".env") as flags:
        assert not flags
    config.chat_id = 123
    config.process_label = "task:current"
    fresh = build_subprocess_env(config, base_env=parent)
    assert fresh["DUCTOR_CHAT_ID"] == "123"
    assert fresh["DUCTOR_TASK_ID"] == "current"


def test_subprocess_env_works_without_env_file(tmp_path: Path) -> None:
    """No .env file should not break subprocess env construction."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    config = CLIConfig(working_dir=str(workspace))
    clear_cache()
    env = build_subprocess_env(config)

    assert env is not None
    assert "DUCTOR_AGENT_NAME" in env


def test_subprocess_env_sets_task_id_for_task_label(tmp_path: Path) -> None:
    """Background-task labels (task:<id>) expose DUCTOR_TASK_ID to the subprocess."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    config = CLIConfig(working_dir=str(workspace), process_label="task:abc123")
    clear_cache()
    env = build_subprocess_env(config)

    assert env is not None
    assert env["DUCTOR_TASK_ID"] == "abc123"


def test_subprocess_env_omits_task_id_for_other_labels(tmp_path: Path) -> None:
    """Non-task labels (main, ns:*, interagent:*) must not leak DUCTOR_TASK_ID."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    for label in ("main", "ns:build", "interagent:worker"):
        config = CLIConfig(working_dir=str(workspace), process_label=label)
        clear_cache()
        env = build_subprocess_env(config)

        assert env is not None
        assert "DUCTOR_TASK_ID" not in env


def test_docker_wrap_sets_task_id_for_task_label(tmp_path: Path) -> None:
    """Docker exec gets DUCTOR_TASK_ID as an -e flag for task labels."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    config = CLIConfig(
        working_dir=str(workspace),
        docker_container="test-container",
        process_label="task:abc123",
    )
    clear_cache()
    with docker_wrap(["codex"], config) as (cmd, _):
        assert "DUCTOR_TASK_ID=abc123" in cmd


def test_docker_secrets_stay_out_of_argv_and_client_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("EXAMPLE_TOKEN", raising=False)
    monkeypatch.setenv("EXISTING_VAR", "from-host")
    (tmp_path / ".env").write_text(
        'export EXAMPLE_TOKEN="hello # world=two"\n'
        "DOCKER_HOST=untrusted\nEXISTING_VAR=from-dotenv\nGEMINI_API_KEY=from-dotenv\n"
    )
    config = CLIConfig(
        working_dir=tmp_path / "workspace",
        docker_container="sandbox",
        transcribe_command="example --credential hidden",
    )
    extra = {"GEMINI_API_KEY": "from-provider"}
    with docker_wrap(["gemini"], config, extra_env=extra) as (cmd, cwd):
        assert cwd is None
        assert "hidden" not in str(cmd)
        assert "from-provider" not in str(cmd)
        assert "hello #" not in str(cmd)
        assert "untrusted" not in str(cmd)
        assert "DOCKER_HOST" not in os.environ
        env_path = Path(cmd[cmd.index("--env-file") + 1])
        if os.name == "posix":
            assert env_path.stat().st_mode & 0o077 == 0
        assert set(env_path.read_text().splitlines()) == {
            "EXAMPLE_TOKEN=hello # world=two",
            "DOCKER_HOST=untrusted",
            "GEMINI_API_KEY=from-provider",
            "DUCTOR_TRANSCRIBE_COMMAND=example --credential hidden",
        }
    assert not env_path.exists()


async def test_docker_env_cleanup_on_spawn_failure(tmp_path: Path) -> None:
    config = CLIConfig(working_dir=tmp_path, docker_container="sandbox")
    (tmp_path / ".env").write_text("API_SECRET_FOR_TEST=secret")
    env_paths: list[Path] = []

    def fail_spawn(*args: str, **_kwargs: object) -> None:
        assert "secret" not in str(args)
        env_path = Path(args[args.index("--env-file") + 1])
        assert env_path.is_file()
        env_paths.append(env_path)
        raise OSError("spawn failure")

    with (
        patch("asyncio.create_subprocess_exec", side_effect=fail_spawn),
        pytest.raises(OSError, match="spawn failure"),
    ):
        await CodexCLI(config).send("hi")
    assert len(env_paths) == 1
    assert not env_paths[0].exists()


def test_docker_rejects_multiline_extra_env(tmp_path: Path) -> None:
    config = CLIConfig(working_dir=tmp_path, docker_container="sandbox")
    with (
        pytest.raises(ValueError, match="environment"),
        docker_wrap(["gemini"], config, extra_env={"GEMINI_API_KEY": "key\nOTHER=unsafe"}),
    ):
        pytest.fail("invalid secret accepted")
