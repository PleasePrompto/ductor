"""Parse OpenCode NDJSON without treating unstructured CLI output as an answer."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from ductor_bot.cli._log_redact import redact_error_text
from ductor_bot.cli.stream_events import (
    AssistantTextDelta,
    ResultEvent,
    StreamEvent,
    ThinkingEvent,
    ToolUseEvent,
)

INVALID_OUTPUT = "OpenCode returned an incomplete or invalid response. Check the CLI and model."
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,255}")
_PART_TYPES = {"text": "text", "reasoning": "reasoning", "tool_use": "tool"}


def _decode(line: str) -> dict[str, Any]:
    try:
        data = json.loads(line)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _session_id(data: dict[str, Any]) -> str | None:
    value = data.get("sessionID")
    return value if isinstance(value, str) and _SESSION_ID.fullmatch(value) else None


def extract_opencode_session_id(line: str) -> str | None:
    """Return a validated session ID from a single event."""
    return _session_id(_decode(line))


@dataclass(slots=True)
class OpenCodeEvents:
    """Track a single CLI response and reject data from any other session."""

    session_id: str | None = None
    _text: list[str] = field(default_factory=list)
    _usage: dict[str, int] = field(default_factory=dict)
    _turns: int = 0
    _cost: float | None = None
    _pending: bool = False
    _failure: ResultEvent | None = None

    def feed(self, line: str) -> list[StreamEvent]:
        """Emit only well-formed content. A failed stream stays failed until exit."""
        if self._failure or not line.strip():
            return []
        data = _decode(line)
        kind = data.get("type")
        if (
            not isinstance(kind, str)
            or not kind
            or (
                kind != "error"
                and (data.get("error") or data.get("isError") or data.get("is_error"))
            )
        ):
            return self._fail()
        if kind not in _PART_TYPES and kind not in ("step_start", "step_finish", "error"):
            # New metadata types can be ignored without forwarding their content.
            return []
        session_id = _session_id(data)
        if not session_id or (self.session_id is not None and session_id != self.session_id):
            return self._fail()
        self.session_id = session_id
        if kind == "error":
            return self._fail(_error_message(data), session_id=session_id)
        return self._part(kind, data.get("part", {}))

    def _part(self, kind: str, part: object) -> list[StreamEvent]:
        if not isinstance(part, dict) or part.get("sessionID", self.session_id) != self.session_id:
            return self._fail()
        if kind == "step_start":
            self._turns += 1
            self._pending = True
            return []
        if kind == "step_finish":
            if part.get("reason") == "error":
                return self._fail()
            self._finish_step(part)
            return []
        return self._content(kind, part)

    def _content(self, kind: str, part: dict[str, Any]) -> list[StreamEvent]:
        if part.get("type") != _PART_TYPES[kind]:
            return self._fail()
        if kind == "tool_use":
            name = part.get("tool") or part.get("name")
            if not isinstance(name, str) or not name:
                return self._fail()
            state = part.get("state")
            params = state.get("input") if isinstance(state, dict) else None
            tool_id = part.get("id")
            return [
                ToolUseEvent(
                    type="assistant",
                    tool_name=name,
                    tool_id=tool_id if isinstance(tool_id, str) else None,
                    parameters=params if isinstance(params, dict) else None,
                )
            ]
        text = part.get("text")
        if not isinstance(text, str) or not _valid_text(text):
            return self._fail()
        if kind == "reasoning":
            return [ThinkingEvent(type="assistant", text=text)]
        self._text.append(text)
        return [AssistantTextDelta(type="assistant", text=text)]

    def _finish_step(self, part: dict[str, Any]) -> None:
        self._pending = part.get("reason") in ("tool-calls", "tool_calls")
        tokens = part.get("tokens")
        if not isinstance(tokens, dict):
            tokens = {}
        for key in ("input", "output", "total"):
            value = _number(tokens.get(key))
            if value is not None:
                field_name = f"{key}_tokens"
                self._usage[field_name] = self._usage.get(field_name, 0) + int(value)

        cost = _number(tokens.get("costUSD", tokens.get("cost")))
        if cost is None:
            incoming, outgoing = _number(tokens.get("costIn")), _number(tokens.get("costOut"))
            if incoming is not None and outgoing is not None:
                cost = incoming + outgoing
        if cost is None:
            cost = _number(part.get("cost", part.get("costUSD")))
        if cost is not None and math.isfinite(total := (self._cost or 0.0) + cost):
            self._cost = total

    def _fail(
        self, message: str = INVALID_OUTPUT, *, session_id: str | None = None
    ) -> list[StreamEvent]:
        self._failure = ResultEvent(
            type="result", result=message, is_error=True, session_id=session_id
        )
        return [self._failure]

    def finish(self, *, separator: str = "") -> ResultEvent:
        """A missing terminal result must never trigger a second execution."""
        if self._failure:
            return self._failure
        text = separator.join(self._text).strip()
        if self._pending or not text:
            return ResultEvent(type="result", result=INVALID_OUTPUT, is_error=True)
        return ResultEvent(
            type="result",
            result=text,
            session_id=self.session_id,
            usage=self._usage,
            total_cost_usd=self._cost,
            num_turns=self._turns or None,
        )


def parse_opencode_json(
    raw: str, *, expected_session: str | None = None
) -> tuple[str, str | None, dict[str, Any], dict[str, Any], int | None, bool, float | None]:
    """Collect a one-shot reply, preserving the existing provider tuple format."""
    if not raw.strip():
        return "", None, {}, {}, None, True, None
    parser = OpenCodeEvents(expected_session)
    for line in raw.split("\n"):
        parser.feed(line)
    result = parser.finish(separator="\n")
    return (
        result.result,
        result.session_id,
        result.usage,
        result.model_usage,
        result.num_turns,
        result.is_error,
        result.total_cost_usd,
    )


def parse_opencode_stream_line(line: str) -> list[StreamEvent]:
    """Parse one standalone line. Use OpenCodeEvents for a full response."""
    return OpenCodeEvents().feed(line)


def _valid_text(value: str) -> bool:
    """Reject invalid Unicode including isolated surrogates from JSON escapes."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return "\ufffd" not in value


def _number(value: object) -> float | None:
    """Provider usage is optional. Invalid counters should never crash a turn."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if number >= 0 and math.isfinite(number) else None


def _error_message(data: dict[str, Any]) -> str:
    """Never stringify the whole provider error, which may contain request data."""
    error = data.get("error")
    candidates = [error, data.get("message")]
    if isinstance(error, dict):
        detail = error.get("data")
        candidates = [
            detail.get("message") if isinstance(detail, dict) else None,
            error.get("message"),
            error.get("name"),
        ]
    for message in candidates:
        if isinstance(message, str) and message.strip():
            return redact_error_text(message) or INVALID_OUTPUT
    return INVALID_OUTPUT
