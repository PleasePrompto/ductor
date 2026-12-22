"""Redact environment assignments and sensitive diagnostic text."""

from __future__ import annotations

import re

_PRIVATE_FLAGS = {"--agents", "--append-system-prompt", "--system-prompt"}
_VISIBLE_ENV_KEYS = {
    "DUCTOR_HOME",
    "DUCTOR_AGENT_NAME",
    "DUCTOR_TRANSPORT",
    "DUCTOR_CHAT_ID",
    "DUCTOR_TOPIC_ID",
    "DUCTOR_TASK_ID",
    "DUCTOR_INTERAGENT_PORT",
    "DUCTOR_INTERAGENT_HOST",
    "DUCTOR_SHARED_MEMORY_PATH",
    "TZ",
    "PYTHONPATH",
    "HOME",
    "LANG",
    "CONTAINER",
    "PLAYWRIGHT_BROWSERS_PATH",
}


def _redact_assignment(value: str, *, force: bool = False) -> str:
    key, separator, raw_value = value.partition("=")
    if not separator:
        return value
    if not force and (value.startswith("-") or " " in key or "/" in key):
        return value
    if key in _VISIBLE_ENV_KEYS:
        return f"{key}={raw_value}"
    return f"{key}=***"


def redact_cmd_for_log(cmd: list[str]) -> list[str]:
    """Return a copy of *cmd* with environment values safe for logs."""
    redacted: list[str] = []
    expects_env = False
    for arg in cmd:
        flag, equals, _ = arg.partition("=")
        if redacted and redacted[-1] in _PRIVATE_FLAGS:
            redacted.append("<redacted>")
        elif equals and flag in _PRIVATE_FLAGS:
            redacted.append(flag + "=<redacted>")
        elif expects_env:
            redacted.append(_redact_assignment(arg, force=True))
            expects_env = False
        elif arg in {"-e", "--env"}:
            redacted.append(arg)
            expects_env = True
        elif arg.startswith("--env="):
            redacted.append("--env=" + _redact_assignment(arg.removeprefix("--env="), force=True))
        elif arg.startswith("-e="):
            redacted.append("-e=" + _redact_assignment(arg.removeprefix("-e="), force=True))
        elif arg.startswith("-e") and arg != "-e" and "=" in arg[2:]:
            redacted.append("-e" + _redact_assignment(arg[2:], force=True))
        else:
            redacted.append(_redact_assignment(arg))
    return redacted


# Drop the rest of a credential-bearing line. Values can be quoted, contain
# spaces or span a JSON field. Never truncate a value before matching it.
_SECRET_LINE = re.compile(
    r"""(?ix)\b(?:[\w-]{0,64}[_-])?(?:api[_-]?key|(?:access|refresh)[_-]?token|"""
    r"""auth(?:orization)?|password|passwd|secret|credential|private[_-]?key|token|cookie)"""
    r"""\b["']?\s*(?:[:=]|[ \t]+)[^\r\n]*"""
)
_CREDENTIAL = re.compile(
    r"(?i)\b(?:bearer\s+|sk-|gh[pousr]_|github_pat_|xox[baprs]-|\d{6,}:)[\w.~+/=-]+"
)
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\r\n]*PRIVATE KEY-----|\Z)"
)
_LOCATION = re.compile(r"""(?i)(?:\b\w+://|(?<!\w)(?:[a-z]:[\\/]|/|~/))[^\s"']+""")


def redact_error_text(value: str, *, max_length: int = 500) -> str:
    """Bound diagnostic excerpts and remove common credentials, URLs and paths."""
    if max_length <= 0:
        return ""
    # Bound regex work on arbitrary CLI output and retain enough lookahead
    # to identify a credential near the output limit.
    text = value[: max_length + 512].strip()
    text = _PRIVATE_KEY.sub("[redacted]", text)
    text = _SECRET_LINE.sub("[redacted]", text)
    text = _CREDENTIAL.sub("[redacted]", text)
    text = _LOCATION.sub("[redacted]", text)
    return "".join(char for char in text if char.isprintable() or char == "\n")[:max_length]
