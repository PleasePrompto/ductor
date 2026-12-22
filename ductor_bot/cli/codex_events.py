"""JSONL output parser for the OpenAI Codex CLI."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from ductor_bot.cli.stream_events import (
    AssistantTextDelta,
    ResultEvent,
    StreamEvent,
    SystemInitEvent,
    ThinkingEvent,
    ToolUseEvent,
)

logger = logging.getLogger(__name__)


_THINKING = re.compile(r"<thinking>.*?(?:</thinking>|\Z)", re.IGNORECASE | re.DOTALL)


def _visible_text(value: object) -> str:
    """Keep the answer if a mislabeled assistant item also contains a thinking block."""
    if not isinstance(value, str):
        return ""
    return _THINKING.sub("", value).strip() if "<thinking>" in value.lower() else value


def _tool_parameters(item: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("arguments", "parameters", "input"):
        value = item.get(key)
        if isinstance(value, dict):
            return value
    if isinstance(item.get("command"), str):
        return {"command": item["command"]}
    if isinstance(item.get("path"), str):
        return {"path": item["path"]}
    return None


def parse_codex_jsonl(raw: str) -> tuple[str, str | None, dict[str, Any] | None]:
    """Parse Codex JSONL output into (result_text, thread_id, usage)."""
    lines = raw.strip().splitlines()
    result_parts: list[str] = []
    thread_id: str | None = None
    usage: dict[str, Any] | None = None

    seen: set[str] = set()
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue

        data = _try_parse_json(stripped)
        if data is None:
            continue

        thread_id = _extract_thread_id(data, thread_id)
        usage = _extract_usage(data, usage)
        item = data.get("item")
        if isinstance(item, dict) and _tool_event(item, data.get("type")):
            tool_id = item.get("id")
            if not isinstance(tool_id, str) or tool_id not in seen:
                result_parts.clear()
                if isinstance(tool_id, str):
                    seen.add(tool_id)
        _extract_text(data, result_parts)

    return "\n".join(result_parts).strip(), thread_id, usage


def _try_parse_json(line: str) -> dict[str, Any] | None:
    """Try to parse a line as JSON dict, return None on failure."""
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        logger.debug("Codex: skipping unparseable JSONL line")
        return None
    return data if isinstance(data, dict) else None


def _extract_thread_id(data: dict[str, Any], current: str | None) -> str | None:
    """Extract thread_id from thread.started event or top-level field."""
    if current is not None:
        return current
    if data.get("type") == "thread.started" and isinstance(data.get("thread_id"), str):
        tid: str = data["thread_id"]
        return tid.strip()
    if isinstance(data.get("thread_id"), str):
        fallback_tid: str = data["thread_id"]
        return fallback_tid.strip()
    return current


def _extract_usage(data: dict[str, Any], current: dict[str, Any] | None) -> dict[str, Any] | None:
    """Extract usage from turn.completed event; fall back to top-level only when unknown.

    ``turn.completed`` is the authoritative source.  Usage dicts on intermediate
    events are ignored so a later partial event cannot overwrite the final total.
    """
    if data.get("type") == "turn.completed":
        raw_usage = data.get("usage")
        if isinstance(raw_usage, dict):
            return raw_usage
        # turn.completed without usage — keep whatever we have
        return current
    # Only use non-turn.completed usage when we have nothing yet
    if current is None:
        raw_usage = data.get("usage")
        if isinstance(raw_usage, dict):
            return raw_usage
    return current


def _tool_event(item: dict[str, Any], event_type: object) -> bool:
    """File changes can have a completion event without an earlier start."""
    kind = item.get("type")
    if not isinstance(kind, str):
        return False
    if kind == "file_change" and event_type == "item.completed":
        return True
    return event_type == "item.started" and (
        kind in _CODEX_ITEM_TOOL_MAP or kind in {"mcp_tool_call", "collab_tool_call"}
    )


def _extract_text(data: dict[str, Any], parts: list[str]) -> None:
    """Extract assistant text from Codex events.

    Only ``item.completed`` events are used for ``agent_message`` items to
    avoid triple-duplication across started/updated/completed.
    """
    event_type = data.get("type", "")

    if event_type in ("item.started", "item.updated", "item.completed"):
        _extract_item_text(data, parts, event_type)
        return

    if event_type == "message" and data.get("role") == "assistant":
        _extract_message_blocks(data, parts)
        return

    _extract_fallback_text(data, parts)


def _extract_item_text(data: dict[str, Any], parts: list[str], event_type: str) -> None:
    """Extract text from item events (only ``item.completed`` for agent messages)."""
    item = data.get("item")
    if (
        isinstance(item, dict)
        and item.get("type") == "agent_message"
        and event_type == "item.completed"
    ):
        text = _visible_text(item.get("text"))
        if text:
            parts.append(text)


def _extract_message_blocks(data: dict[str, Any], parts: list[str]) -> None:
    """Extract text blocks from a ``message`` event."""
    for block in data.get("content", []):
        if isinstance(block, dict) and block.get("type") == "text":
            text = _visible_text(block.get("text"))
            if text:
                parts.append(text)


def _extract_fallback_text(data: dict[str, Any], parts: list[str]) -> None:
    """Fallback: extract text from items with no explicit event type."""
    item = data.get("item")
    if isinstance(item, dict) and isinstance(item.get("text"), str):
        item_type = str(item.get("type", "")).lower()
        if item_type in ("", "agent_message"):
            parts.append(_visible_text(item["text"]))


# -- Normalised single-line parser --

_CODEX_ITEM_TOOL_MAP: dict[str, str] = {
    "command_execution": "Bash",
    "file_change": "Edit",
    "web_search": "WebSearch",
    "todo_list": "TodoWrite",
}


def parse_codex_stream_event(line: str) -> list[StreamEvent]:
    """Parse a single Codex JSONL line into normalised stream events."""
    stripped = line.strip()
    if not stripped:
        return []

    data = _try_parse_json(stripped)
    if data is None:
        logger.warning("Skipping malformed Codex event")
        return []

    return _dispatch_codex_event(data)


def _dispatch_codex_event(data: dict[str, Any]) -> list[StreamEvent]:
    """Route a parsed Codex event to the appropriate handler."""
    event_type = data.get("type", "")

    if event_type == "thread.started":
        logger.debug("Codex event parsed type=%s", event_type)
        tid = data.get("thread_id")
        return [
            SystemInitEvent(
                type="system",
                subtype="init",
                session_id=tid if isinstance(tid, str) else None,
            ),
        ]

    if event_type == "turn.completed":
        logger.debug("Codex event parsed type=%s", event_type)
        raw_usage = data.get("usage")
        return [
            ResultEvent(
                type="result",
                usage=raw_usage if isinstance(raw_usage, dict) else {},
            ),
        ]

    if event_type == "turn.failed":
        logger.debug("Codex event parsed type=%s", event_type)
        error = data.get("error", {})
        msg = error.get("message", "") if isinstance(error, dict) else ""
        return [ResultEvent(type="result", result=msg, is_error=True)]

    if event_type in ("item.started", "item.updated", "item.completed"):
        return _parse_codex_item(data)

    return []


def _parse_codex_item(data: dict[str, Any]) -> list[StreamEvent]:
    """Convert a Codex item event into normalised stream events.

    ``agent_message`` text is only emitted from ``item.completed`` to avoid
    triple-duplication.  Tool indicators are emitted from ``item.started``
    so they appear immediately.
    """
    item = data.get("item")
    if not isinstance(item, dict):
        return []

    event_type = data.get("type", "")
    item_type = item.get("type", "")

    if item_type == "agent_message":
        if event_type != "item.completed":
            return []
        text = _visible_text(item.get("text"))
        return [AssistantTextDelta(type="assistant", text=text)] if text else []

    if item_type == "reasoning":
        return [ThinkingEvent(type="assistant", text=item.get("text", ""))]

    return _parse_tool_item(item, item_type, event_type)


def _parse_tool_item(item: dict[str, Any], item_type: str, event_type: str) -> list[StreamEvent]:
    """Normalize tool labels without interpreting tool arguments as assistant output."""
    if not _tool_event(item, event_type):
        return []
    if item_type in {"mcp_tool_call", "collab_tool_call"}:
        fallback = "MCP" if item_type == "mcp_tool_call" else "Agent"
        name = item.get("name") or item.get("tool_name") or item.get("tool") or fallback
    else:
        name = _CODEX_ITEM_TOOL_MAP[item_type]
    tool_id = item.get("id")
    return [
        ToolUseEvent(
            type="assistant",
            tool_name=str(name),
            tool_id=tool_id if isinstance(tool_id, str) else None,
            parameters=_tool_parameters(item),
        )
    ]


class CodexThinkingFilter:
    """Suppress intermediate agent text that precedes tool calls.

    Buffers ``AssistantTextDelta`` events.  When a ``ToolUseEvent`` arrives the
    buffered text is discarded (it was the model "thinking aloud" before a tool
    call).  When any other non-thinking event arrives the buffer is flushed
    first so final response text is preserved.
    """

    def __init__(self) -> None:
        self._buffered: list[StreamEvent] = []
        self._tools: set[str] = set()

    def process(self, event: StreamEvent) -> list[StreamEvent]:
        """Process one event, returning zero or more events to emit."""
        if isinstance(event, AssistantTextDelta):
            self._buffered.append(event)
            return []

        if isinstance(event, ToolUseEvent):
            if event.tool_id is not None:
                if event.tool_id in self._tools:
                    return []
                self._tools.add(event.tool_id)
            self._buffered.clear()
            return [event]

        if isinstance(event, ThinkingEvent):
            return [event]

        result = list(self._buffered)
        self._buffered.clear()
        result.append(event)
        return result

    def flush(self) -> list[StreamEvent]:
        """Flush remaining buffered events (call at stream end)."""
        events = list(self._buffered)
        self._buffered.clear()
        return events
