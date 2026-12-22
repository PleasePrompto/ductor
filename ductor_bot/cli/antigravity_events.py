"""Parse one AGY headless turn. Only matching assistant text is public."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID

from ductor_bot.cli.stream_events import AssistantTextDelta, ResultEvent
from ductor_bot.cli.types import CLIResponse
from ductor_bot.text.response_format import classify_cli_error


def agy_input(prompt: str) -> str:
    """Encode exactly one user turn, even if the prompt itself contains JSON lines."""
    return json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"


@dataclass(slots=True)
class AntigravityTurn:
    """Validate identities before streaming and require a successful terminal event."""

    expected: str | None = None
    conversation: str | None = None
    completed: ResultEvent | None = None
    invalid: bool = False

    def feed(self, line: str) -> AssistantTextDelta | None:
        if self.invalid or not line.strip():
            return None
        try:
            return self._event(json.loads(line))
        except (ValueError, RecursionError):
            self.invalid = True
        return None

    def _event(self, event: object) -> AssistantTextDelta | None:
        if not isinstance(event, dict) or self.completed or event.get("error"):
            raise ValueError
        kind = event.get("event")
        if kind == "init":
            key = event.get("conversation_id")
            if (
                self.conversation
                or not isinstance(key, str)
                or str(UUID(key)) != key
                or (self.expected and self.expected != key)
            ):
                raise ValueError
            self.conversation = key
            return None
        if kind not in ("step_update", "result") or not self.conversation:
            raise ValueError
        body = event.get(kind)
        if not isinstance(body, dict) or body.get("conversation_id") != self.conversation:
            raise ValueError
        if kind == "result":
            self.completed = self._result(body)
        elif body.get("step_type") == "agent_response":
            text = body.get("text_delta")
            if isinstance(text, str) and text:
                return AssistantTextDelta(type="assistant", text=text)
        return None

    def _result(self, data: dict[str, object]) -> ResultEvent:
        text = data.get("response")
        if data.get("status") != "SUCCESS" or not isinstance(text, str) or not text.strip():
            raise ValueError
        raw = data.get("usage")
        usage = {}
        if isinstance(raw, dict):
            for key in ("input_tokens", "output_tokens", "cache_read_tokens", "thinking_tokens"):
                count = raw.get(key)
                if type(count) is int and count >= 0:
                    usage[key] = count
        return ResultEvent(
            type="result", session_id=self.conversation, result=text, usage=usage, returncode=0
        )

    def finish(self, code: int | None, stderr: bytes = b"") -> ResultEvent:
        if code == 0 and not self.invalid and self.completed:
            return self.completed
        error = classify_cli_error(stderr[:2000].decode(errors="replace"))
        return ResultEvent(
            type="result",
            is_error=True,
            returncode=code,
            result=error
            or "Antigravity did not complete this turn. Check the CLI login and stream-json support.",
        )


def parse_agy_result(stdout: bytes, code: int | None) -> CLIResponse:
    """Validate a scheduled one-shot turn without publishing logs or tool data."""
    turn = AntigravityTurn()
    for line in stdout.decode(errors="replace").splitlines():
        turn.feed(line)
    event = turn.finish(code)
    return CLIResponse(result=event.result, is_error=event.is_error, returncode=code)
