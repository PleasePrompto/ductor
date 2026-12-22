"""Explicit, stdin-only Oh My Pi sessions with verified terminal output."""

from __future__ import annotations

import json
import math
from collections.abc import AsyncGenerator
from shutil import which
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from ductor_bot.cli.base import BaseCLI, CLIConfig, docker_wrap
from ductor_bot.cli.executor import SubprocessSpec, run_oneshot_subprocess
from ductor_bot.cli.stream_events import ResultEvent, StreamEvent
from ductor_bot.cli.types import CLIResponse
from ductor_bot.config import OMP_SUPPORTED_EFFORTS, valid_omp_selector

if TYPE_CHECKING:
    from ductor_bot.cli.timeout_controller import TimeoutController

_FAILED = "Oh My Pi did not complete this request. Check the CLI and model on the host."


def _failure(code: int | None = None) -> CLIResponse:
    return CLIResponse(result=_FAILED, is_error=True, returncode=code)


def omp_command(
    binary: str, selector: str, effort: str, *, tools: bool, resume: str | None = None
) -> tuple[list[str], str]:
    """Never use --continue. A session-less invocation can auto-resume another chat."""
    if not valid_omp_selector(selector):
        raise ValueError("Invalid Oh My Pi model selector")
    if resume is not None and str(UUID(resume)) != resume:
        raise ValueError("Invalid Oh My Pi session ID")
    session_id = resume or str(uuid4())
    cmd = [
        binary,
        "--print",
        "--mode",
        "json",
        "--model",
        selector,
        "--resume" if resume else "--session-id",
        session_id,
        "--no-extensions",
        "--auto-approve" if tools else "--no-tools",
    ]
    if effort in OMP_SUPPORTED_EFFORTS:
        cmd.extend(["--thinking", effort])
    return cmd, session_id


def _terminal(stdout: bytes, expected_id: str) -> dict[str, object] | None:
    """Only the current terminal loop can supply a reply. Ignore internal pauses."""
    initialized = False
    last = None
    for line in stdout.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if (
            not isinstance(event, dict)
            or event.get("type") == "error"
            or event.get("isError")
            or event.get("is_error")
            or event.get("error")
        ):
            return None
        if last is not None and event.get("type") in ("agent_start", "message_start", "turn_start"):
            return None
        if event.get("type") == "session":
            if initialized or event.get("id") != expected_id:
                return None
            initialized = True
        if event.get("type") == "agent_end" and event.get("isTerminal") is True:
            messages = event.get("messages")
            if (
                not initialized
                or not isinstance(messages, list)
                or not messages
                or last is not None
            ):
                return None
            last = messages[-1]
    return last if isinstance(last, dict) else None


def parse_omp_result(stdout: bytes, code: int | None, expected_id: str) -> CLIResponse:
    """Reject malformed, interrupted or failed transcripts without echoing provider data."""
    if code != 0:
        return _failure(code)
    try:
        final = _terminal(stdout, expected_id)
    except (ValueError, RecursionError):
        return _failure(code)
    if (
        not final
        or final.get("role") != "assistant"
        or final.get("stopReason") != "stop"
        or final.get("errorMessage")
    ):
        return _failure(code)
    content = final.get("content")
    if not isinstance(content, list):
        return _failure(code)
    text = "".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    )
    if not text.strip():
        return _failure(code)
    usage = final.get("usage")
    counts = {}
    total = None
    if isinstance(usage, dict):
        for key in ("input", "output"):
            value = usage.get(key)
            if isinstance(value, int) and value >= 0:
                counts[f"{key}_tokens"] = value
        cost = usage.get("cost")
        amount = cost.get("total") if isinstance(cost, dict) else None
        if isinstance(amount, (float, int)) and 0 <= amount < 1e9 and math.isfinite(amount):
            total = float(amount)
    return CLIResponse(
        session_id=expected_id, result=text, returncode=code, usage=counts, total_cost_usd=total
    )


class OmpCLI(BaseCLI):
    """Buffer text until both the terminal event and process status are known."""

    def __init__(self, config: CLIConfig) -> None:
        self._config = config

    async def send(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> CLIResponse:
        cfg = self._config
        binary = "omp" if cfg.docker_container else which("omp")
        if not binary or continue_session or cfg.cli_parameters:
            return _failure()
        try:
            cmd, expected_id = omp_command(
                binary,
                cfg.model or "",
                cfg.reasoning_effort,
                tools=cfg.omp_allow_tools and cfg.permission_mode == "bypassPermissions",
                resume=resume_session,
            )
            stdin = "\n\n".join(
                part for part in (cfg.system_prompt, cfg.append_system_prompt, prompt) if part
            )
            with docker_wrap(cmd, cfg, interactive=True) as (exec_cmd, cwd):
                return await run_oneshot_subprocess(
                    config=cfg,
                    spec=SubprocessSpec(
                        exec_cmd, cwd, prompt, timeout_seconds, timeout_controller, stdin_text=stdin
                    ),
                    parse_output=lambda stdout, _stderr, code: parse_omp_result(
                        stdout, code, expected_id
                    ),
                    provider_label="Oh My Pi",
                )
        except (OSError, ValueError):
            return _failure()

    async def send_streaming(
        self,
        prompt: str,
        resume_session: str | None = None,
        continue_session: bool = False,
        timeout_seconds: float | None = None,
        timeout_controller: TimeoutController | None = None,
    ) -> AsyncGenerator[StreamEvent, None]:
        result = await self.send(
            prompt, resume_session, continue_session, timeout_seconds, timeout_controller
        )
        yield ResultEvent(
            type="result",
            session_id=result.session_id,
            is_error=result.is_error,
            result="__TIMEOUT__" if result.timed_out else result.result,
            returncode=result.returncode,
            usage=result.usage,
            total_cost_usd=result.total_cost_usd,
        )
