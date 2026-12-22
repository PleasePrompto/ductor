"""Tests for cli/base.py: docker_wrap helper."""

from __future__ import annotations

from pathlib import PureWindowsPath

from ductor_bot.cli.base import CLIConfig, docker_wrap


def test_docker_wrap_without_container() -> None:
    cmd = ["claude", "-p", "hello"]
    cfg = CLIConfig(docker_container="", chat_id=123, working_dir="/workspace")
    with docker_wrap(cmd, cfg) as (result_cmd, cwd):
        assert result_cmd == cmd
        assert cwd == "/workspace"


def test_docker_wrap_with_container() -> None:
    cmd = ["claude", "-p", "hello"]
    cfg = CLIConfig(docker_container="my-sandbox", chat_id=42, working_dir="/workspace")
    with docker_wrap(cmd, cfg) as (result_cmd, cwd):
        assert result_cmd == [
            "docker",
            "exec",
            "-w",
            "/ductor/workspace",
            "-e",
            "DUCTOR_CHAT_ID=42",
            "-e",
            "DUCTOR_TRANSPORT=tg",
            "-e",
            "DUCTOR_AGENT_NAME=main",
            "-e",
            "DUCTOR_INTERAGENT_PORT=8799",
            "-e",
            "DUCTOR_HOME=/ductor",
            "-e",
            "DUCTOR_SHARED_MEMORY_PATH=/ductor/SHAREDMEMORY.md",
            "-e",
            "DUCTOR_INTERAGENT_HOST=host.docker.internal",
            "my-sandbox",
            "claude",
            "-p",
            "hello",
        ]
        assert cwd is None


def test_docker_wrap_interactive() -> None:
    cmd = ["gemini", "--output-format", "json"]
    cfg = CLIConfig(docker_container="my-sandbox", chat_id=42, working_dir="/workspace")
    with docker_wrap(cmd, cfg, interactive=True) as (result_cmd, cwd):
        assert result_cmd == [
            "docker",
            "exec",
            "-i",
            "-w",
            "/ductor/workspace",
            "-e",
            "DUCTOR_CHAT_ID=42",
            "-e",
            "DUCTOR_TRANSPORT=tg",
            "-e",
            "DUCTOR_AGENT_NAME=main",
            "-e",
            "DUCTOR_INTERAGENT_PORT=8799",
            "-e",
            "DUCTOR_HOME=/ductor",
            "-e",
            "DUCTOR_SHARED_MEMORY_PATH=/ductor/SHAREDMEMORY.md",
            "-e",
            "DUCTOR_INTERAGENT_HOST=host.docker.internal",
            "my-sandbox",
            "gemini",
            "--output-format",
            "json",
        ]
        assert cwd is None


def test_docker_wrap_preserves_full_command() -> None:
    cmd = ["claude", "-p", "test", "--model", "opus", "--verbose"]
    cfg = CLIConfig(docker_container="sandbox", chat_id=1, working_dir="/w")
    with docker_wrap(cmd, cfg) as (result_cmd, _):
        assert result_cmd[-6:] == cmd


def test_docker_wrap_injects_chat_id() -> None:
    cmd = ["codex", "exec"]
    cfg = CLIConfig(docker_container="box", chat_id=999, working_dir="/w")
    with docker_wrap(cmd, cfg) as (result_cmd, _):
        assert "DUCTOR_CHAT_ID=999" in result_cmd


# -- Multi-agent: sub-agent uses container-relative paths --------------------


def test_docker_wrap_sub_agent_container_paths() -> None:
    """Sub-agent working_dir maps to /ductor/agents/<name>/workspace inside container."""
    cmd = ["claude", "-p", "hi"]
    cfg = CLIConfig(
        docker_container="sandbox",
        chat_id=1,
        working_dir="/home/user/.ductor/agents/test/workspace",
        agent_name="test",
    )
    with docker_wrap(cmd, cfg) as (result_cmd, cwd):
        assert cwd is None
        # -w sets correct sub-agent workspace
        w_idx = result_cmd.index("-w")
        assert result_cmd[w_idx + 1] == "/ductor/agents/test/workspace"
        # DUCTOR_HOME is the sub-agent home inside the container
        assert "DUCTOR_HOME=/ductor/agents/test" in result_cmd
        # Shared memory is at the root
        assert "DUCTOR_SHARED_MEMORY_PATH=/ductor/SHAREDMEMORY.md" in result_cmd


def test_docker_wrap_main_agent_container_paths() -> None:
    """Main agent working_dir maps to /ductor/workspace inside container."""
    cmd = ["claude", "-p", "hi"]
    cfg = CLIConfig(
        docker_container="sandbox",
        chat_id=1,
        working_dir="/home/user/.ductor/workspace",
        agent_name="main",
    )
    with docker_wrap(cmd, cfg) as (result_cmd, _):
        w_idx = result_cmd.index("-w")
        assert result_cmd[w_idx + 1] == "/ductor/workspace"
        assert "DUCTOR_HOME=/ductor" in result_cmd
        assert "DUCTOR_SHARED_MEMORY_PATH=/ductor/SHAREDMEMORY.md" in result_cmd


def test_docker_wrap_sub_agent_windows_paths_are_posix() -> None:
    """Windows host paths must be normalized to POSIX paths inside Docker."""
    cmd = ["gemini", "--output-format", "stream-json"]
    cfg = CLIConfig(
        docker_container="sandbox",
        chat_id=1,
        working_dir=PureWindowsPath(r"C:\Users\me\.ductor\agents\seismic-bot\workspace"),
        agent_name="seismic-bot",
    )
    with docker_wrap(cmd, cfg, interactive=True) as (result_cmd, _):
        w_idx = result_cmd.index("-w")
        assert result_cmd[w_idx + 1] == "/ductor/agents/seismic-bot/workspace"
        assert "DUCTOR_HOME=/ductor/agents/seismic-bot" in result_cmd
