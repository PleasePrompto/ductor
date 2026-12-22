"""Base types and abstract interface for CLI backends."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import sys
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ductor_bot.cli._log_redact import redact_cmd_for_log
from ductor_bot.cli.stream_events import StreamEvent
from ductor_bot.cli.types import CLIResponse, task_id_from_label
from ductor_bot.infra.env_secrets import docker_env_file

if TYPE_CHECKING:
    from ductor_bot.cli.process_registry import ProcessRegistry
    from ductor_bot.cli.timeout_controller import TimeoutController

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"


def _win_feed_stdin(process: asyncio.subprocess.Process, data: str) -> None:
    """Write prompt to stdin and close on Windows; no-op on POSIX."""
    if _IS_WINDOWS and process.stdin is not None:
        process.stdin.write(data.encode())
        process.stdin.close()


async def _feed_stdin_and_close(
    process: asyncio.subprocess.Process,
    data: str,
) -> None:
    """Write prompt to stdin and close the writer gracefully."""
    writer = getattr(process, "stdin", None)
    if writer is None:
        return

    with contextlib.suppress(BrokenPipeError, ConnectionResetError, RuntimeError, ValueError):
        writer.write(data.encode())
        drain_result = writer.drain()
        if inspect.isawaitable(drain_result):
            await drain_result

    writer.close()
    wait_closed = getattr(writer, "wait_closed", None)
    if wait_closed is None:
        return
    with contextlib.suppress(
        BrokenPipeError,
        ConnectionResetError,
        RuntimeError,
        OSError,
        ValueError,
    ):
        closed_result = wait_closed()
        if inspect.isawaitable(closed_result):
            await closed_result


def add_cli_opt(cmd: list[str], flag: str, value: str | None) -> None:
    """Append a ``flag value`` pair to *cmd* when *value* is truthy."""
    if value:
        cmd += [flag, value]


def format_cli_cmd(cmd: list[str], *, redact: bool = True, opt_prefix: str | None = "--") -> str:
    """Render *cmd* as a log-safe string: long values truncated, optionally redacted.

    Args:
        cmd: The command argv.
        redact: Redact env-assignment values via :func:`redact_cmd_for_log`.
        opt_prefix: Only truncate a long value when the preceding arg starts
            with this prefix; ``None`` truncates every long value.
    """
    display = redact_cmd_for_log(cmd) if redact else cmd
    safe = [
        (c[:80] + "...")
        if len(c) > 80 and (opt_prefix is None or (i > 0 and display[i - 1].startswith(opt_prefix)))
        else c
        for i, c in enumerate(display)
    ]
    return " ".join(safe)


@dataclass(slots=True)
class CLIConfig:
    """Configuration for any CLI wrapper."""

    provider: str = "claude"
    working_dir: str | Path = "."
    model: str | None = None
    system_prompt: str | None = None
    append_system_prompt: str | None = None
    max_turns: int | None = None
    max_budget_usd: float | None = None
    allowed_tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    permission_mode: str = "bypassPermissions"
    docker_container: str = ""
    # Reasoning effort: used by Codex (-c model_reasoning_effort) and Claude (--effort).
    reasoning_effort: str = "medium"
    # Codex-specific fields (ignored by Claude provider):
    sandbox_mode: str = "read-only"
    images: list[str] = field(default_factory=list)
    instructions: str | None = None
    # Process tracking (shared across providers):
    process_registry: ProcessRegistry | None = None
    chat_id: int = 0
    topic_id: int | None = None
    process_label: str = "main"
    # Gemini-specific auth fallback:
    gemini_api_key: str | None = None
    # Extra CLI parameters (provider-specific):
    cli_parameters: list[str] = field(default_factory=list)
    # Transport identification (for routing results back):
    transport: str = "tg"
    # Multi-agent identification:
    agent_name: str = "main"
    interagent_port: int = 8799
    # External transcription hooks (#66) — empty strings keep built-in strategies.
    transcribe_command: str = ""
    video_transcribe_command: str = ""
    # Fixed agent workspace, distinct from a project-specific process cwd.
    workspace: str | Path | None = None
    claude_account_dir: str | None = None
    omp_allow_tools: bool = False

    @property
    def ductor_home(self) -> Path:
        workspace = Path(self.workspace if self.workspace is not None else self.working_dir)
        return workspace.parent if workspace.name == "workspace" else workspace

    @property
    def main_home(self) -> Path:
        home = self.ductor_home
        if self.agent_name != "main" and home.parent.name == "agents":
            return home.parent.parent
        return home


_CONTAINER_DUCTOR_MOUNT = "/ductor"


def _to_container_path(host_path: Path, main_home: Path) -> str:
    """Map a host path under *main_home* to its container equivalent.

    The Docker container mounts the root ductor home at ``/ductor``.
    """
    rel = host_path.relative_to(main_home)
    if str(rel) == ".":
        return _CONTAINER_DUCTOR_MOUNT
    return f"{_CONTAINER_DUCTOR_MOUNT}/{rel.as_posix()}"


def _docker_env_flags(
    config: CLIConfig,
    container_home: str,
    container_shared: str,
) -> list[str]:
    """Build the ``-e KEY=VAL`` argv flags for ``docker exec``."""
    env_flags: list[str] = [
        "-e",
        f"DUCTOR_CHAT_ID={config.chat_id}",
        "-e",
        f"DUCTOR_TRANSPORT={config.transport}",
        "-e",
        f"DUCTOR_AGENT_NAME={config.agent_name}",
        "-e",
        f"DUCTOR_INTERAGENT_PORT={config.interagent_port}",
        "-e",
        f"DUCTOR_HOME={container_home}",
        "-e",
        f"DUCTOR_SHARED_MEMORY_PATH={container_shared}",
        "-e",
        "DUCTOR_INTERAGENT_HOST=host.docker.internal",
    ]
    if config.topic_id:
        env_flags += ["-e", f"DUCTOR_TOPIC_ID={config.topic_id}"]
    if task_id := task_id_from_label(config.process_label):
        env_flags += ["-e", f"DUCTOR_TASK_ID={task_id}"]
    return env_flags


@contextlib.contextmanager
def docker_wrap(
    cmd: list[str],
    config: CLIConfig,
    *,
    extra_env: dict[str, str] | None = None,
    interactive: bool = False,
) -> Iterator[tuple[list[str], str | None]]:
    """Wrap a CLI command for Docker execution if a container is set.

    *interactive* adds ``-i`` to keep stdin open (required for providers
    that pipe the prompt via stdin, e.g. Gemini).

    Keep the context open until the client exits so Docker can read
    its private environment file for this invocation.
    """
    if not config.docker_container:
        yield cmd, str(Path(config.working_dir).resolve())
        return

    logger.debug("docker_wrap container=%s", config.docker_container)
    working_dir = Path(config.working_dir)
    ductor_home = config.ductor_home
    main_home = config.main_home

    container_cwd = _to_container_path(working_dir, main_home)
    container_home = _to_container_path(ductor_home, main_home)
    container_shared = _to_container_path(main_home / "SHAREDMEMORY.md", main_home)
    flags = _docker_env_flags(config, container_home, container_shared)
    overrides = dict(extra_env or {})
    if config.transcribe_command:
        overrides["DUCTOR_TRANSCRIBE_COMMAND"] = config.transcribe_command
    if config.video_transcribe_command:
        overrides["DUCTOR_VIDEO_TRANSCRIBE_COMMAND"] = config.video_transcribe_command
    with docker_env_file(main_home / ".env", overrides) as secrets:
        stdin_flag = ["-i"] if interactive else []
        yield (
            [
                "docker",
                "exec",
                *stdin_flag,
                "-w",
                container_cwd,
                *flags,
                *secrets,
                config.docker_container,
                *cmd,
            ],
            None,
        )


def host_path_to_container(host_path: str) -> str | None:
    """Translate a host path under the ductor home to its container path.

    The Docker container bind-mounts the ductor home at ``/ductor``.  Returns
    ``None`` when *host_path* is not under the mounted home so callers can fail
    loudly instead of passing a path the container cannot read.
    """
    from ductor_bot.workspace.paths import resolve_paths

    prefix = str(resolve_paths().ductor_home)
    if host_path.startswith(prefix):
        return _CONTAINER_DUCTOR_MOUNT + host_path[len(prefix) :].replace("\\", "/")
    return None


def docker_prompt_tmp_dir() -> str:
    """Return the bind-mounted tmp dir for prompt files, creating it if needed.

    Prompt files handed to a containerized CLI must live under the ductor home
    so they are readable through the ``/ductor`` mount.
    """
    from ductor_bot.workspace.paths import resolve_paths

    tmp_dir = resolve_paths().ductor_home / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return str(tmp_dir)


async def _cleanup_file(path: str | None) -> None:
    """Delete a temporary file from an async context (best effort)."""
    if not path:
        return
    with contextlib.suppress(OSError):
        await asyncio.to_thread(Path(path).unlink, missing_ok=True)


class BaseCLI(ABC):
    """Abstract interface for CLI backends (Claude, Codex, etc.)."""

    @abstractmethod
    async def send(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> CLIResponse: ...

    @abstractmethod
    def send_streaming(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> AsyncGenerator[StreamEvent, None]: ...
