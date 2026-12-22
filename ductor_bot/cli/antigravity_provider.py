"""Async wrapper around the Antigravity CLI (agy)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import TYPE_CHECKING

from ductor_bot.cli._log_redact import redact_cmd_for_log
from ductor_bot.cli.antigravity_events import parse_antigravity_json
from ductor_bot.cli.antigravity_runtime import antigravity_process_env
from ductor_bot.cli.base import BaseCLI, CLIConfig
from ductor_bot.cli.executor import build_subprocess_env
from ductor_bot.cli.process_registry import ProcessRegistry, TrackedProcess
from ductor_bot.cli.stream_events import AssistantTextDelta, ResultEvent, StreamEvent
from ductor_bot.cli.types import CLIResponse
from ductor_bot.config import ANTIGRAVITY_MODELS
from ductor_bot.infra.platform import CREATION_FLAGS as _CREATION_FLAGS
from ductor_bot.infra.process_tree import force_kill_process_tree
from ductor_bot.text.response_format import classify_cli_error

# Reuse the cross-platform directory-link helper (symlink with Windows junction
# fallback) to work around agy's hidden-dotted-workspace bug; see
# _safe_agy_workspace below.
from ductor_bot.workspace.skill_sync import _create_dir_link

if TYPE_CHECKING:
    from ductor_bot.cli.timeout_controller import TimeoutController

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 300.0  # 5 minutes, matches agy --print-timeout default


class AntigravityCLI(BaseCLI):
    """Async wrapper around the Antigravity CLI (agy).

    agy has no headless streaming protocol: ``--print`` is one-shot and
    ``--prompt-interactive`` is a bubbletea TUI that needs a real ``/dev/tty``
    a subprocess does not have. Both :meth:`send` and :meth:`send_streaming`
    drive the same ``--print`` command.

    Only the subprocess's own stdout identifies this turn. Multiple chats can
    share the same cwd, so neither the cwd cache nor a transcript's timestamp
    establishes ownership. An empty response is an error.

    agy flags reference:
      --print / -p <prompt>   Non-interactive single-shot
      --continue / -c         Continue most recent conversation
      --conversation <id>     Resume a specific conversation
      --dangerously-skip-permissions  Auto-approve all tools
      --print-timeout <dur>   Timeout for --print mode (default 5m)
      --model <id>            Select a model (see ``agy models``)
      --add-dir <dir>         Add workspace directory
      --log-file <path>       Override log file
    """

    def __init__(self, config: CLIConfig) -> None:
        self._config = config
        self._working_dir = Path(config.working_dir).resolve()
        self._cli = "agy"
        self._agy_workspace_cache: Path | None = None
        logger.info("AntigravityCLI: cwd=%s model=%s", self._working_dir, config.model)

    @property
    def _agy_workspace(self) -> Path:
        """Path agy accepts as a workspace; resolved lazily on first use.

        agy rejects any workspace whose path has a dot-prefixed ancestor (e.g.
        ~/.ductor/workspace) and falls back to its scratch sandbox, so the
        workspace is exposed through a non-dotted symlink. That symlink is
        created only here -- when agy is actually about to run -- so it never
        appears for users who only use claude/codex/gemini.
        """
        if self._agy_workspace_cache is None:
            self._agy_workspace_cache = _safe_agy_workspace(self._working_dir)
        return self._agy_workspace_cache

    def _build_command(
        self,
        prompt: str,
        *,
        resume_session: str | None = None,
        continue_session: bool = False,
    ) -> list[str]:
        """Build the full ``agy`` command.

        ``--print`` is a string flag that consumes the *next* token as the
        prompt, so it must come last with the prompt immediately after it.
        Otherwise ``agy --print --model X <prompt>`` makes agy treat
        ``--model`` as the prompt and silently drops both the real prompt and
        the requested model (falling back to its default).
        """
        cmd = [self._cli]

        # Ground agy in ductor's per-agent workspace so its tools operate there
        # instead of falling back to agy's own scratch sandbox
        # (~/.gemini/antigravity-cli/scratch). Because agy keys conversations by
        # cwd, this also keeps main agent, sub-agents and topics that use
        # distinct working dirs isolated.
        cmd += ["--add-dir", str(self._agy_workspace)]

        if self._config.model and self._config.model not in ANTIGRAVITY_MODELS:
            cmd += ["--model", self._config.model]

        # Session resume / continue
        if resume_session:
            cmd += ["--conversation", resume_session]
        elif continue_session and not self._config.chat_id:
            # Never resume a workspace-wide latest conversation for a chat.
            cmd += ["--continue"]

        # Auto-approve when bypass mode is set
        if self._config.permission_mode == "bypassPermissions":
            cmd += ["--dangerously-skip-permissions"]

        cmd.extend(self._config.cli_parameters)

        # --print and its prompt value MUST be last and adjacent (see docstring).
        cmd += ["--print", prompt]
        return cmd

    def _host_command(self, cmd: list[str]) -> tuple[list[str], str]:
        """Return a host-execution command.

        Antigravity is a host CLI. The standard Docker sandbox image does not
        include ``agy`` or its user auth state, so running it through
        ``docker exec`` produces an OCI "agy not found" error.
        """
        if self._config.docker_container:
            logger.info("Antigravity runs on host; ignoring Docker container for agy")
        return cmd, str(self._agy_workspace)

    # -- Process tracking -----------------------------------------------------

    def _track_process(
        self,
        process: asyncio.subprocess.Process,
    ) -> tuple[ProcessRegistry | None, TrackedProcess | None]:
        """Register a subprocess in ProcessRegistry if tracking is enabled."""
        reg = self._config.process_registry
        tracked = (
            reg.register(
                self._config.chat_id,
                process,
                self._config.process_label,
                topic_id=self._config.topic_id,
            )
            if reg
            else None
        )
        return reg, tracked

    @staticmethod
    def _untrack_process(reg: ProcessRegistry | None, tracked: TrackedProcess | None) -> None:
        """Unregister a previously tracked subprocess."""
        if tracked is not None and reg is not None:
            reg.unregister(tracked)

    # -- Non-streaming --------------------------------------------------------

    async def send(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> CLIResponse:
        """Send a prompt via ``agy --print`` and return the full response."""
        effective_timeout = timeout_seconds or _DEFAULT_TIMEOUT
        cmd = self._build_command(
            prompt,
            resume_session=resume_session,
            continue_session=continue_session,
        )

        cmd, cwd = self._host_command(cmd)
        safe_cmd = _safe_command_for_logging(cmd)
        logger.debug("Antigravity send: %s", safe_cmd)

        env = antigravity_process_env(build_subprocess_env(self._config))
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
            creationflags=_CREATION_FLAGS,
        )

        reg, tracked = self._track_process(proc)

        try:
            timed_out = False
            try:
                communicate_coro = proc.communicate()
                if timeout_controller is not None:
                    stdout_bytes, stderr_bytes = await timeout_controller.run_with_timeout(
                        communicate_coro,
                    )
                else:
                    async with asyncio.timeout(effective_timeout):
                        stdout_bytes, stderr_bytes = await communicate_coro
            except TimeoutError:
                timed_out = True
                logger.warning("Antigravity send timed out")
                force_kill_process_tree(proc.pid)
                stdout_bytes, stderr_bytes = await proc.communicate()
                return CLIResponse(
                    result="Timeout",
                    is_error=True,
                    timed_out=True,
                    returncode=proc.returncode,
                    stderr=stderr_bytes.decode(errors="replace")[:2000] if stderr_bytes else "",
                )
        finally:
            self._untrack_process(reg, tracked)
            if not timed_out and proc.returncode is None:
                force_kill_process_tree(proc.pid)

        stderr = stderr_bytes.decode(errors="replace")[:2000]
        if proc.returncode == 0:
            answer = parse_antigravity_json(stdout_bytes.decode(errors="replace"))
            if answer.strip():
                return CLIResponse(result=answer, returncode=proc.returncode, stderr=stderr)
            logger.warning("Antigravity returned no answer on stdout")

        # stderr may contain credentials or internal paths. Only expose
        # the corresponding localized hint, never a partial stdout answer.
        return CLIResponse(
            result=classify_cli_error(stderr) or "",
            is_error=True,
            returncode=proc.returncode,
            stderr=stderr,
        )

    # -- Streaming ------------------------------------------------------------

    async def send_streaming(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        """Stream a response from agy.

        agy exposes no incremental stream, so this runs the one-shot
        ``--print`` path and emits the answer as a single text delta followed
        by the final result event. This keeps the streaming contract intact
        for the orchestrator while matching what the CLI can actually do.
        """
        response = await self.send(
            prompt,
            resume_session=resume_session,
            continue_session=continue_session,
            timeout_seconds=timeout_seconds,
            timeout_controller=timeout_controller,
        )

        if response.result and not response.is_error:
            yield AssistantTextDelta(type="assistant", text=response.result)

        yield ResultEvent(
            type="result",
            result="__TIMEOUT__" if response.timed_out else response.result,
            is_error=response.is_error,
            returncode=response.returncode,
            session_id=response.session_id,
        )


# -- Module-level helpers -----------------------------------------------------


def _safe_command_for_logging(cmd: list[str]) -> list[str]:
    """Return a command safe for debug logs."""
    safe = [part if len(part) <= 80 else part[:80] + "..." for part in redact_cmd_for_log(cmd)]
    if "--print" in cmd and safe:
        safe[-1] = "<prompt>"
    return safe


# -- Workspace path (workaround for antigravity-cli#20) ------------------------
#
# agy rejects any workspace folder whose path contains a dot-prefixed ancestor
# ("... is hidden: ignore uri") and silently falls back to its scratch sandbox,
# so ductor's ~/.ductor/workspace is never accepted. agy checks the literal path
# it is given, not the resolved target, so a non-dotted directory symlink to the
# real workspace works around it.
# See https://github.com/google-antigravity/antigravity-cli/issues/20


def _safe_agy_workspace(working_dir: Path) -> Path:
    """Return a path agy will accept as a workspace for *working_dir*.

    If *working_dir* has a dot-prefixed ancestor, expose it via a non-dotted
    sibling symlink and return the symlinked path. Falls back to *working_dir*
    if there is no such ancestor or the symlink cannot be created (agy then uses
    its scratch sandbox -- degraded, not broken).
    """
    if "/." not in working_dir.as_posix():
        return working_dir

    parts = working_dir.parts
    for index, segment in enumerate(parts):
        if segment.startswith(".") and segment not in (".", ".."):
            dot_ancestor = Path(*parts[: index + 1])
            link = dot_ancestor.with_name(segment[1:])  # strip the leading dot
            remainder = Path(*parts[index + 1 :]) if index + 1 < len(parts) else Path()
            if _ensure_agy_link(link, dot_ancestor):
                return link / remainder
            return working_dir
    return working_dir


def _ensure_agy_link(link: Path, target: Path) -> bool:
    """Idempotently point the non-dotted *link* at *target*; return success."""
    try:
        if link.is_symlink():
            if link.resolve() == target.resolve():
                return True
            logger.warning("Antigravity workspace alias already points elsewhere")
            return False
        if link.exists():
            # A real directory occupies the path -- never clobber it.
            logger.warning("Antigravity: %s exists and is not a symlink; using scratch", link)
            return False
        link.parent.mkdir(parents=True, exist_ok=True)
        _create_dir_link(link, target)
    except OSError as exc:
        logger.warning("Antigravity: could not link %s -> %s (%s)", link, target, exc)
        return False
    return link.exists()
