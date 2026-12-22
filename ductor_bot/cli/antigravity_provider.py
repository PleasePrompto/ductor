"""Antigravity headless execution through the shared CLI process manager."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from ductor_bot.cli.antigravity_events import AntigravityTurn, agy_input
from ductor_bot.cli.base import BaseCLI, CLIConfig, docker_wrap
from ductor_bot.cli.executor import SubprocessResult, SubprocessSpec, run_streaming_subprocess
from ductor_bot.cli.stream_events import ResultEvent, StreamEvent
from ductor_bot.cli.types import CLIResponse
from ductor_bot.config import ANTIGRAVITY_MODELS, STATIC_EFFORTS
from ductor_bot.workspace.skill_sync import _create_dir_link

if TYPE_CHECKING:
    from ductor_bot.cli.param_resolver import TaskExecutionConfig
    from ductor_bot.cli.timeout_controller import TimeoutController

logger = logging.getLogger(__name__)

_RESERVED = frozenset(
    {
        "continue",
        "c",
        "conversation",
        "r",
        "resume",
        "prompt",
        "print",
        "p",
        "prompt-interactive",
        "i",
        "input-format",
        "output-format",
    }
)


def agy_command(
    executable: str,
    config: CLIConfig | TaskExecutionConfig,
    *,
    resume: str | None = None,
) -> list[str]:
    """The bot owns the session and message framing for every invocation."""
    parameters = config.cli_parameters
    effort = config.reasoning_effort
    model = config.model
    if any(
        arg.startswith("-") and arg.partition("=")[0].lstrip("-") in _RESERVED for arg in parameters
    ):
        raise ValueError("Remove AGY session and input/output options from cli_parameters")
    cmd = [executable, "--input-format", "stream-json", "--output-format", "stream-json"]
    if model and model not in ANTIGRAVITY_MODELS:
        cmd.extend(["--model", model])
    if effort in STATIC_EFFORTS["antigravity"] and not any(
        flag.partition("=")[0] == "--effort" for flag in parameters
    ):
        cmd.extend(["--effort", effort])
    if resume:
        if str(UUID(resume)) != resume:
            raise ValueError("Invalid AGY conversation ID")
        cmd.extend(["--conversation", resume])
    if config.permission_mode == "bypassPermissions":
        cmd.append("--dangerously-skip-permissions")
    return [*cmd, *parameters]


class AntigravityCLI(BaseCLI):
    """Stream a single AGY user message and resume only an explicit conversation."""

    def __init__(self, config: CLIConfig) -> None:
        self._config = config
        self._working_dir = Path(config.working_dir).resolve()
        self._agy_workspace_cache: Path | None = None

    @property
    def _agy_workspace(self) -> Path:
        if self._agy_workspace_cache is None:
            self._agy_workspace_cache = _safe_agy_workspace(self._working_dir)
        return self._agy_workspace_cache

    def _build_command(self, resume_session: str | None = None) -> list[str]:
        cfg = self._config
        cmd = agy_command("agy", cfg, resume=resume_session)
        if not cfg.docker_container:
            cmd += ["--add-dir", str(self._agy_workspace)]
        return cmd

    async def send(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> CLIResponse:
        async for event in self.send_streaming(
            prompt, resume_session, continue_session, timeout_seconds, timeout_controller
        ):
            if isinstance(event, ResultEvent):
                return CLIResponse(
                    result=event.result,
                    is_error=event.is_error,
                    session_id=event.session_id,
                    timed_out=event.result.startswith("__TIMEOUT__"),
                    usage=event.usage,
                    returncode=event.returncode,
                )
        return CLIResponse(is_error=True)

    async def send_streaming(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        cfg = self._config
        turn = AntigravityTurn(expected=resume_session)

        async def receive(line: str) -> AsyncGenerator[StreamEvent, None]:
            if delta := turn.feed(line):
                yield delta

        async def finish(result: SubprocessResult) -> AsyncGenerator[StreamEvent, None]:
            yield turn.finish(result.process.returncode, result.stderr_bytes)

        content = "\n\n".join(
            part for part in (cfg.system_prompt, cfg.append_system_prompt, prompt) if part
        )
        try:
            cmd = self._build_command(resume_session)
            with docker_wrap(cmd, cfg, interactive=True) as (exec_cmd, cwd):
                spec = SubprocessSpec(
                    exec_cmd,
                    str(self._agy_workspace) if cwd else None,
                    prompt,
                    timeout_seconds or 300.0,
                    timeout_controller,
                    stdin_text=agy_input(content),
                )
                async for event in run_streaming_subprocess(
                    cfg, spec, receive, provider_label="Antigravity", post_handler=finish
                ):
                    yield event
        except (OSError, ValueError):
            logger.warning("Failed to run the Antigravity CLI")
            yield turn.finish(None)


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
