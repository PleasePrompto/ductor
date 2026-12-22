"""Async wrapper around the opencode CLI (``opencode``).

opencode headless surface (``opencode run``):

* ``run <message>`` non-interactive single-shot
* ``--format json`` raw NDJSON events on stdout
* ``--session <id>`` / ``--continue`` session continuity
* ``--model <provider>/<model>`` model selection
* ``--auto`` auto-approve permissions that are not explicitly denied
* all prompts are piped through stdin (``opencode run`` reads stdin when
  stdout is not a TTY); there is no ``--prompt-file``-style flag

opencode has no explicit stream ``end`` marker: the process exits when the
session goes idle, so both paths synthesize the final result from the
accumulated text parts.

OpenCode runs through the configured Docker sandbox when enabled. The sandbox
image includes the CLI. Opt into mount_opencode_home to mount OpenCode's XDG config
and data directories so provider credentials and session continuity are
available inside the container.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Iterator
from contextlib import contextmanager
from shutil import which
from typing import TYPE_CHECKING

from ductor_bot.cli._log_redact import redact_error_text
from ductor_bot.cli.base import (
    BaseCLI,
    CLIConfig,
    add_cli_opt,
    docker_wrap,
)
from ductor_bot.cli.executor import SubprocessSpec, run_oneshot_subprocess, run_streaming_subprocess
from ductor_bot.cli.opencode_events import (
    extract_opencode_session_id,
    parse_opencode_json,
    parse_opencode_stream_line,
)
from ductor_bot.cli.stream_events import AssistantTextDelta, ResultEvent, StreamEvent
from ductor_bot.cli.types import CLIResponse

if TYPE_CHECKING:
    from ductor_bot.cli.timeout_controller import TimeoutController

logger = logging.getLogger(__name__)


class OpencodeCLI(BaseCLI):
    """Async wrapper around the opencode CLI."""

    def __init__(self, config: CLIConfig) -> None:
        self._config = config
        self._cli = self._find_cli()

    @staticmethod
    def _find_cli() -> str:
        path = which("opencode")
        if not path:
            msg = (
                "opencode CLI not found on PATH. See "
                "https://github.com/anomalyco/opencode/tree/v1.19.6"
            )
            raise FileNotFoundError(msg)
        return path

    def _build_command(
        self,
        resume_session: str | None = None,
        continue_session: bool = False,
    ) -> list[str]:
        cfg = self._config
        cmd = [self._cli, "run"]

        # Session continuity.
        if resume_session:
            cmd += ["--session", resume_session]
        elif continue_session:
            cmd.append("--continue")

        add_cli_opt(cmd, "--model", cfg.model)

        # Auto-approve tools when bypassing permissions; otherwise opencode
        # auto-rejects permission requests (read-only-ish behavior).
        if cfg.permission_mode == "bypassPermissions":
            cmd.append("--auto")

        cmd += ["--format", "json"]

        if cfg.cli_parameters:
            cmd.extend(cfg.cli_parameters)

        return cmd

    @contextmanager
    def _resolve_exec(self, cmd: list[str]) -> Iterator[tuple[list[str], str | None]]:
        if self._config.docker_container:
            cmd = ["opencode", *cmd[1:]]
        with docker_wrap(cmd, self._config, interactive=True) as execution:
            yield execution

    async def send(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> CLIResponse:
        """Send a prompt and return the final result."""
        cmd = self._build_command(resume_session, continue_session)
        with self._resolve_exec(cmd) as (exec_cmd, use_cwd):
            return await run_oneshot_subprocess(
                config=self._config,
                spec=SubprocessSpec(
                    exec_cmd,
                    use_cwd,
                    prompt,
                    timeout_seconds,
                    timeout_controller,
                    stdin_text=prompt,
                ),
                parse_output=_parse_response,
                provider_label="OpenCode",
            )

    async def send_streaming(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        """Send a prompt and yield stream events as they arrive."""
        accumulated: list[str] = []
        saw_result = False
        session_ids: list[str] = []

        async def line_handler(line: str) -> AsyncGenerator[StreamEvent, None]:
            if not session_ids:
                session_id = extract_opencode_session_id(line)
                if session_id:
                    session_ids.append(session_id)
            for event in parse_opencode_stream_line(line):
                yield event

        cmd = self._build_command(resume_session, continue_session)
        with self._resolve_exec(cmd) as (exec_cmd, use_cwd):
            async for event in run_streaming_subprocess(
                config=self._config,
                spec=SubprocessSpec(
                    exec_cmd,
                    use_cwd,
                    prompt,
                    timeout_seconds,
                    timeout_controller,
                    stdin_text=prompt,
                ),
                line_handler=line_handler,
                provider_label="OpenCode",
            ):
                out, is_result = _finalize_stream_event(event, accumulated, session_ids)
                saw_result = saw_result or is_result
                yield out

        if not saw_result and accumulated:
            yield ResultEvent(
                type="result",
                result="".join(accumulated),
                is_error=False,
                session_id=session_ids[0] if session_ids else None,
            )


def _finalize_stream_event(
    event: StreamEvent,
    accumulated: list[str],
    session_ids: list[str],
) -> tuple[StreamEvent, bool]:
    """Normalize one streamed event: accumulate text and backfill final fields."""
    if isinstance(event, AssistantTextDelta) and event.text:
        accumulated.append(event.text)
    if not isinstance(event, ResultEvent):
        return event, False
    out = event
    # Error events often carry no accumulated text; fill from deltas.
    if not event.result and accumulated:
        out = event.model_copy(update={"result": "".join(accumulated)})
    if not out.session_id and session_ids:
        out = out.model_copy(update={"session_id": session_ids[0]})
    return out, True


def _parse_response(stdout: bytes, stderr: bytes, returncode: int | None) -> CLIResponse:
    """Parse opencode NDJSON stdout into a CLIResponse."""
    stderr_text = redact_error_text(stderr.decode(errors="replace"))

    raw = stdout.decode().strip()
    if not raw:
        logger.error("OpenCode returned empty output (exit=%s)", returncode)
        return CLIResponse(
            result=stderr_text.strip(),
            is_error=True,
            returncode=returncode,
            stderr=stderr_text,
        )

    text, session_id, usage, model_usage, num_turns, is_error, total_cost = parse_opencode_json(raw)
    if returncode not in (None, 0):
        is_error = True

    response = CLIResponse(
        session_id=session_id,
        result=text,
        is_error=is_error,
        returncode=returncode,
        stderr=stderr_text,
        num_turns=num_turns,
        usage=usage,
        model_usage=model_usage,
        total_cost_usd=total_cost,
    )

    if response.is_error:
        logger.error("OpenCode command failed (exit=%s)", returncode)
    return response
