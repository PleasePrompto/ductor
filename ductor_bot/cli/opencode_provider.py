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
from functools import partial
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
from ductor_bot.cli.opencode_events import INVALID_OUTPUT, OpenCodeEvents, parse_opencode_json
from ductor_bot.cli.stream_events import ResultEvent, StreamEvent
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
                parse_output=partial(_parse_response, expected_session=resume_session),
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
        parser = OpenCodeEvents(resume_session)

        async def line_handler(line: str) -> AsyncGenerator[StreamEvent, None]:
            for event in parser.feed(line):
                if not isinstance(event, ResultEvent):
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
                if isinstance(event, ResultEvent):
                    # Timeout or non-zero exit from the shared subprocess executor.
                    yield (
                        event
                        if event.result
                        else event.model_copy(update={"result": INVALID_OUTPUT})
                    )
                    return
                yield event
        yield parser.finish()


def _parse_response(
    stdout: bytes, stderr: bytes, returncode: int | None, *, expected_session: str | None = None
) -> CLIResponse:
    """Parse OpenCode NDJSON and reject raw provider fallback output."""
    stderr_text = redact_error_text(stderr.decode(errors="replace"))

    raw = stdout.decode(errors="replace").strip()
    if not raw:
        logger.error("OpenCode returned empty output (exit=%s)", returncode)
        return CLIResponse(
            result=stderr_text or INVALID_OUTPUT,
            is_error=True,
            returncode=returncode,
            stderr=stderr_text,
        )

    text, session_id, usage, model_usage, num_turns, is_error, total_cost = parse_opencode_json(
        raw, expected_session=expected_session
    )
    if returncode != 0 and not is_error:
        return CLIResponse(
            result=stderr_text or INVALID_OUTPUT,
            stderr=stderr_text,
            is_error=True,
            returncode=returncode,
        )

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
