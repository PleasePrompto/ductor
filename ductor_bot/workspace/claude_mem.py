"""Opt-in, disabled-by-default Claude-Mem (:37777 & MCP) workspace client.

Pure stdlib implementation (``urllib.request`` only; zero new dependencies).
Disabled by default (``enabled=False``, ``allow_save=False``,
``allow_remote=False``) so existing ductor installs perform zero startup work
and zero network calls unless explicitly opted in.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import ipaddress
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

DEFAULT_WORKER_URL = "http://127.0.0.1:37777"
USER_AGENT = "claude-mem-ductor/0.1.0"
MAX_RESPONSE_BYTES = 1_048_576  # 1 MiB hard read cap
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_SCAN_CHARS = 524_288
DEFAULT_MAX_SCRUB_PASSES = 8
SEMANTIC_MIN_QUERY_CHARS = 20

LOCAL_MCP_COMMAND: tuple[str, ...] = ("npx", "-y", "claude-mem@17.18.1", "mcp")
HOSTED_MCP_URL = "https://cmem.ai/api/mcp"
HOSTED_OAUTH_REGISTER_URL = "https://cmem.ai/oauth/register"

_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PROJECT_SLUG_RE = re.compile(r"[^a-z0-9-]+")

_TABLE_OBS_ID_RE = re.compile(r"^\s*\|\s*#(\d+)\s*\|")
_HEADING_OBS_ID_RE = re.compile(
    r"^\s*(?:#{1,6}\s*(?:Observation\s+)?|\*\*|-\s*\*\*)?#(\d+)\b(?!\s*Prompt)",
    re.IGNORECASE,
)
_USER_PROMPT_RE = re.compile(r"^\s*(?:#{1,6}\s*)?User\s+Prompt\s+#\d+\b", re.IGNORECASE)

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?"
            r"(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)",
            re.IGNORECASE,
        ),
        "[REDACTED PRIVATE KEY]",
    ),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{12,}\b", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{12,}\b", re.IGNORECASE), "[REDACTED]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"), "[REDACTED]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED]"),
    (re.compile(r"\bxox[bpas]-[0-9A-Za-z-]{10,}\b", re.IGNORECASE), "[REDACTED]"),
)

_SENSITIVE_KEY_RE = re.compile(
    r"(?:authorization|api[_-]?key|token|secret|pass(?:word|wd)?|"
    r"private[_-]?key|bearer|cookie|credential)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ScrubResult:
    """Result of linear-time ``<private>`` tag scrubbing."""

    text: str
    truncated: bool = False
    pass_exhausted: bool = False


@dataclass
class ClaudeMemConfig:
    """Configuration for the opt-in Claude-Mem worker client.

    Disabled by default: ``enabled=False``, ``allow_save=False``, and
    ``allow_remote=False``.
    """

    enabled: bool = False
    worker_url: str = DEFAULT_WORKER_URL
    project: str = ""
    token: str = ""
    allow_save: bool = False
    allow_remote: bool = False
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS
    max_scrub_passes: int = DEFAULT_MAX_SCRUB_PASSES
    locked_project: str = ""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP 3xx redirects without following them."""

    def redirect_request(  # noqa: PLR0913, PLR0917  -- stdlib HTTPRedirectHandler signature
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"HTTP redirects are disabled ({code})",
            headers,
            fp,
        )


def _truthy_env(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def derive_project_id(workspace_dir: str | Path) -> str:
    """Derive a deterministic ``<basename>-<sha256_8>`` project identifier."""
    resolved = Path(workspace_dir).expanduser().resolve()
    raw_name = resolved.name.lower() or "workspace"
    slug = _PROJECT_SLUG_RE.sub("-", raw_name).strip("-") or "workspace"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
    return f"{slug[:48]}-{digest}"


def validate_project(project: str | None) -> str | None:
    """Validate project identifier; return stripped string or ``None`` if invalid."""
    if not isinstance(project, str):
        return None
    if _CTRL_RE.search(project):
        return None
    cleaned = project.strip()
    if not cleaned or len(cleaned) > 128:
        return None
    return cleaned


def is_loopback_host(hostname: str | None) -> bool:
    """Return True only for explicit loopback hosts (no decimal/hex tricks)."""
    if not hostname:
        return False
    host = hostname.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    host = host.split("%", 1)[0].rstrip(".")
    if host == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return addr.is_loopback


def validate_worker_url(
    raw_url: str | None,
    *,
    allow_remote: bool = False,
    has_token: bool = False,
) -> tuple[str | None, str | None]:
    """Validate ``worker_url`` per request.

    Returns ``(normalized_base_url, error_code)``.
    """
    err: str | None = None
    normalized: str | None = None
    if not isinstance(raw_url, str) or not raw_url.strip() or _CTRL_RE.search(raw_url):
        return None, "invalid_worker_url"
    try:
        parsed = urllib.parse.urlsplit(raw_url.strip())
    except ValueError:
        return None, "invalid_worker_url"

    scheme = parsed.scheme.lower()
    invalid_parts = (
        scheme not in {"http", "https"}
        or parsed.username is not None
        or parsed.password is not None
        or bool(parsed.query)
        or bool(parsed.fragment)
        or not parsed.netloc
        or not parsed.hostname
    )
    if invalid_parts:
        err = "invalid_worker_url"
    elif not is_loopback_host(parsed.hostname):
        if not allow_remote:
            err = "remote_worker_disallowed"
        elif scheme != "https" and (has_token or allow_remote):
            err = "remote_https_required"
    if err is None:
        normalized = urllib.parse.urlunsplit(
            (scheme, parsed.netloc, parsed.path.rstrip("/"), "", "")
        )
    return normalized, err


def _validate_token(raw_token: str | None) -> tuple[str, bool]:
    if not isinstance(raw_token, str):
        return "", True
    if _CTRL_RE.search(raw_token):
        return "", False
    return raw_token.strip(), True


def _is_private_opener(text: str, idx: int) -> bool:
    if text[idx : idx + 8].lower() != "<private":
        return False
    if idx + 8 >= len(text):
        return True
    nxt = text[idx + 8]
    return nxt in {">", "/"} or nxt.isspace()


def _is_private_closer(text: str, idx: int) -> bool:
    if text[idx : idx + 9].lower() != "</private":
        return False
    if idx + 9 >= len(text):
        return True
    nxt = text[idx + 9]
    return nxt == ">" or nxt.isspace()


def _find_tag_end(text: str, start: int) -> tuple[int | None, bool]:
    """Scan a ``<private ...>`` or ``</private ...>`` tag respecting quotes.

    Returns ``(gt_index_or_none, self_closing)``.
    """
    n = len(text)
    quote: str | None = None
    i = start
    last_non_space = ""
    while i < n:
        ch = text[i]
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in {"'", '"'}:
            quote = ch
        elif ch == ">":
            return i, last_non_space == "/"
        elif not ch.isspace():
            last_non_space = ch
        i += 1
    return None, False


def _step_private_tag(
    text: str,
    idx: int,
    frames: list[bool],
) -> tuple[int, bool, bool]:
    """Handle an opener or closer at *idx*; return ``(next_idx, modified, abort_eof)``."""
    if _is_private_opener(text, idx):
        end, self_closing = _find_tag_end(text, idx + 8)
        if end is None:
            return len(text), True, True
        if not self_closing:
            frames.append(False)
        return end + 1, True, False
    if _is_private_closer(text, idx):
        end, _ = _find_tag_end(text, idx + 9)
        if end is None:
            return len(text), True, bool(frames)
        if frames:
            frames.pop()
        return end + 1, True, False
    return idx, False, False


def _single_pass_private_strip(text: str) -> tuple[str, bool]:
    """Strip ``<private>...</private>`` blocks in O(n) time without regexes.

    Returns ``(stripped_text, modified)``.
    """
    n = len(text)
    out: list[str] = []
    frames: list[bool] = []
    i = 0
    modified = False

    while i < n:
        if text[i] == "<":
            next_i, matched, abort_eof = _step_private_tag(text, i, frames)
            if matched:
                modified = True
                if abort_eof:
                    return "".join(out), True
                i = next_i
                continue
        if not frames:
            out.append(text[i])
        i += 1

    return "".join(out), modified


def scrub_private_tags(
    text: str,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> ScrubResult:
    """Linear-time, quote-aware ``<private>`` scrubber with fail-closed guards.

    Prevents reconstructed ``</private>`` closers from leaking original outer
    scopes, enforces ``max_scan_chars`` (``truncated=True`` with empty output),
    and fails closed (empty output, ``pass_exhausted=True``) if pass count is
    exhausted.
    """
    if not text:
        return ScrubResult(text="")
    if max_scan_chars <= 0 or len(text) > max_scan_chars:
        return ScrubResult(text="", truncated=True, pass_exhausted=False)
    if max_passes <= 0:
        return ScrubResult(text="", truncated=False, pass_exhausted=True)

    current = text
    for _ in range(max_passes):
        stripped, modified = _single_pass_private_strip(current)
        current = stripped
        if not modified or not current:
            return ScrubResult(text=current)

    _, still_modified = _single_pass_private_strip(current)
    if still_modified:
        return ScrubResult(text="", truncated=False, pass_exhausted=True)
    return ScrubResult(text=current)


def strip_private_tags(
    text: str,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> str:
    """Return scrubbed text, failing closed to ``""`` on truncation or exhaustion."""
    return scrub_private_tags(
        text,
        max_scan_chars=max_scan_chars,
        max_passes=max_passes,
    ).text


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens, API keys, and PEM private key blocks."""
    if not text:
        return ""
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def _scrub_and_redact_text(
    text: str,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> tuple[str, ScrubResult]:
    res = scrub_private_tags(
        text,
        max_scan_chars=max_scan_chars,
        max_passes=max_passes,
    )
    if res.truncated or res.pass_exhausted:
        return "", res
    return redact_secrets(res.text), res


def redact_metadata(
    metadata: Mapping[str, Any] | None,
    *,
    max_scan_chars: int = DEFAULT_MAX_SCAN_CHARS,
    max_passes: int = DEFAULT_MAX_SCRUB_PASSES,
) -> tuple[dict[str, Any], bool]:
    """Scrub ``<private>`` tags and redact secrets across metadata keys & values.

    Returns ``(sanitized_dict, aborted)`` where ``aborted`` is True if any field
    hit the scan cap or pass exhaustion.
    """
    if metadata is None:
        return {}, False
    return _sanitize_mapping(
        metadata,
        max_scan_chars=max_scan_chars,
        max_passes=max_passes,
    )


def _sanitize_value(
    value: Any,
    *,
    max_scan_chars: int,
    max_passes: int,
) -> tuple[Any, bool]:
    if isinstance(value, str):
        cleaned, res = _scrub_and_redact_text(
            value,
            max_scan_chars=max_scan_chars,
            max_passes=max_passes,
        )
        return cleaned, res.truncated or res.pass_exhausted
    if isinstance(value, Mapping):
        return _sanitize_mapping(value, max_scan_chars=max_scan_chars, max_passes=max_passes)
    if isinstance(value, list | tuple):
        items: list[Any] = []
        for elem in value:
            sanitized, aborted = _sanitize_value(
                elem,
                max_scan_chars=max_scan_chars,
                max_passes=max_passes,
            )
            if aborted:
                return [], True
            items.append(sanitized)
        return items, False
    return value, False


def _sanitize_mapping(
    mapping: Mapping[str, Any],
    *,
    max_scan_chars: int,
    max_passes: int,
) -> tuple[dict[str, Any], bool]:
    out: dict[str, Any] = {}
    for raw_key, val in mapping.items():
        key_str = str(raw_key)
        clean_key, key_res = _scrub_and_redact_text(
            key_str,
            max_scan_chars=max_scan_chars,
            max_passes=max_passes,
        )
        if key_res.truncated or key_res.pass_exhausted:
            return {}, True
        if _SENSITIVE_KEY_RE.search(key_str) or _SENSITIVE_KEY_RE.search(clean_key):
            out[clean_key or "[REDACTED_KEY]"] = "[REDACTED]"
            continue
        clean_val, aborted = _sanitize_value(
            val,
            max_scan_chars=max_scan_chars,
            max_passes=max_passes,
        )
        if aborted:
            return {}, True
        out[clean_key] = clean_val
    return out, False


def filter_project_rows(rows: Sequence[Any], expected_project: str) -> list[dict[str, Any]]:
    """Defensively drop any row missing, nulling, or mismatching ``project``."""
    filtered: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_project = row.get("project")
        if not isinstance(row_project, str) or row_project != expected_project:
            continue
        filtered.append(dict(row))
    return filtered


def _iter_timeline_texts(payload: Mapping[str, Any]) -> list[str]:
    texts: list[str] = []
    content_items = payload.get("content")
    if isinstance(content_items, list):
        texts.extend(
            item["text"]
            for item in content_items
            if isinstance(item, Mapping) and isinstance(item.get("text"), str)
        )
    if isinstance(payload.get("text"), str):
        texts.append(payload["text"])
    return texts


def _extract_observation_ids(text: str) -> list[int]:
    """Extract structural observation IDs while ignoring User Prompt & prose refs."""
    ids: list[int] = []
    seen: set[int] = set()
    for line in text.splitlines():
        if _USER_PROMPT_RE.match(line):
            continue
        match = _TABLE_OBS_ID_RE.match(line) or _HEADING_OBS_ID_RE.match(line)
        if not match:
            continue
        obs_id = int(match.group(1))
        if obs_id > 0 and obs_id not in seen:
            seen.add(obs_id)
            ids.append(obs_id)
    return ids


def resolve_config(
    *,
    workspace_dir: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ClaudeMemConfig:
    """Build a disabled-by-default ``ClaudeMemConfig`` from environment variables."""
    env = os.environ if environ is None else environ
    enabled = _truthy_env(env.get("CLAUDE_MEM_ENABLED"))
    allow_save = _truthy_env(env.get("CLAUDE_MEM_ALLOW_SAVE"))
    allow_remote = _truthy_env(env.get("CLAUDE_MEM_ALLOW_REMOTE"))
    worker_url = (env.get("CLAUDE_MEM_WORKER_URL") or DEFAULT_WORKER_URL).strip()
    token = env.get("CLAUDE_MEM_TOKEN") or ""

    raw_env_project = env.get("CLAUDE_MEM_PROJECT")
    locked_project = ""
    project = ""
    if raw_env_project is not None:
        valid_env_project = validate_project(raw_env_project)
        locked_project = valid_env_project if valid_env_project is not None else "__INVALID__"
        project = valid_env_project or ""
    elif workspace_dir is not None:
        project = derive_project_id(workspace_dir)

    return ClaudeMemConfig(
        enabled=enabled,
        worker_url=worker_url,
        project=project,
        token=token,
        allow_save=allow_save,
        allow_remote=allow_remote,
        locked_project=locked_project,
    )


def build_mcp_preset(
    transport: Literal["stdio", "http"] = "stdio",
    *,
    project: str | None = None,
) -> dict[str, Any]:
    """Return a pinned MCP server configuration snippet (opt-in only)."""
    if transport == "http":
        return {
            "mcpServers": {
                "claude-mem": {
                    "type": "http",
                    "url": HOSTED_MCP_URL,
                    "oauth": {
                        "registrationUrl": HOSTED_OAUTH_REGISTER_URL,
                        "pkce": True,
                    },
                }
            }
        }
    if transport != "stdio":
        raise ValueError(f"Unsupported MCP transport: {transport}")

    server_cfg: dict[str, Any] = {
        "command": LOCAL_MCP_COMMAND[0],
        "args": list(LOCAL_MCP_COMMAND[1:]),
    }
    valid = validate_project(project)
    if valid is not None:
        server_cfg["env"] = {"CLAUDE_MEM_PROJECT": valid}
    return {"mcpServers": {"claude-mem": server_cfg}}


class ClaudeMemClient:
    """Hardened, opt-in client for the ``claude-mem`` ``:37777`` local worker."""

    def __init__(self, config: ClaudeMemConfig | None = None) -> None:
        self.config = config if config is not None else ClaudeMemConfig()

    def _effective_project(
        self, caller_project: str | None = None
    ) -> tuple[str | None, str | None]:
        if self.config.locked_project == "__INVALID__":
            return None, "invalid_project"
        if self.config.locked_project:
            if caller_project is not None and caller_project.strip() != self.config.locked_project:
                return None, "project_mismatch"
            return self.config.locked_project, None

        configured = validate_project(self.config.project)
        if configured is None:
            return None, "invalid_project"
        if caller_project is not None and caller_project.strip() != configured:
            return None, "project_mismatch"
        return configured, None

    def _revalidate_request_target(
        self,
        *,
        include_auth: bool,
    ) -> tuple[str | None, dict[str, str], str | None]:
        if not self.config.enabled:
            return None, {}, "disabled"

        token, token_ok = _validate_token(self.config.token)
        if not token_ok:
            return None, {}, "invalid_token"

        base_url, url_err = validate_worker_url(
            self.config.worker_url,
            allow_remote=self.config.allow_remote,
            has_token=bool(token),
        )
        if url_err is not None or base_url is None:
            return None, {}, url_err or "invalid_worker_url"

        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if include_auth and token:
            headers["X-Claude-Mem-Token"] = token
            headers["Authorization"] = f"Bearer {token}"
        return base_url, headers, None

    def _request_json(
        self,
        method: str,
        path_and_query: str,
        *,
        body: Mapping[str, Any] | None = None,
        include_auth: bool = True,
    ) -> dict[str, Any]:
        base_url, headers, err = self._revalidate_request_target(include_auth=include_auth)
        if err is not None or base_url is None:
            return {"ok": False, "offline": False, "error": err or "invalid_config"}

        url = f"{base_url}{path_and_query}"
        payload_bytes: bytes | None = None
        if body is not None:
            payload_bytes = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(  # noqa: S310  -- URL scheme/loopback validated above
            url,
            data=payload_bytes,
            headers=headers,
            method=method,
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler(),
        )
        try:
            with opener.open(req, timeout=self.config.timeout_seconds) as resp:
                return self._decode_response(resp)
        except urllib.error.HTTPError as exc:
            status = exc.code
            if 300 <= status < 400:
                return {
                    "ok": False,
                    "offline": False,
                    "status": status,
                    "error": "redirect_blocked",
                }
            return {"ok": False, "offline": False, "status": status, "error": f"http_{status}"}
        except http.client.IncompleteRead:
            return {"ok": False, "offline": False, "error": "truncated_response"}
        except (urllib.error.URLError, TimeoutError, OSError):
            return {"ok": False, "offline": True, "error": "worker_offline"}

    def _parse_content_length(self, resp: Any) -> tuple[int | None, str | None]:
        raw_cl = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
        if raw_cl is None:
            return None, None
        try:
            declared_len = int(raw_cl.strip())
        except ValueError:
            return None, "invalid_content_length"
        if declared_len < 0 or declared_len > MAX_RESPONSE_BYTES:
            return None, "response_too_large"
        return declared_len, None

    def _decode_response(self, resp: Any) -> dict[str, Any]:
        status = getattr(resp, "status", 200)
        declared_len, cl_err = self._parse_content_length(resp)
        if cl_err is not None:
            return {"ok": False, "offline": False, "status": status, "error": cl_err}

        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return {"ok": False, "offline": False, "status": status, "error": "response_too_large"}
        if declared_len is not None and len(raw) != declared_len:
            return {"ok": False, "offline": False, "status": status, "error": "truncated_response"}
        if not raw:
            return {"ok": True, "offline": False, "status": status, "data": {}}
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
            return {"ok": False, "offline": False, "status": status, "error": "invalid_json"}
        return {"ok": True, "offline": False, "status": status, "data": parsed}

    # ------------------------------------------------------------------
    # Verified :37777 Routes
    # ------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        """Call ``GET /api/health`` with zero auth headers."""
        res = self._request_json("GET", "/api/health", include_auth=False)
        if not res["ok"]:
            return res
        data = res["data"] if isinstance(res["data"], Mapping) else {}
        return {"ok": True, "offline": False, "status": res["status"], "health": dict(data)}

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        obs_type: str | None = None,
        result_type: str | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Call ``GET /api/search?format=json`` with strict project isolation."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {"ok": False, "offline": False, "error": proj_err, "observations": []}

        trimmed = (query or "").strip()
        if not trimmed:
            return {"ok": True, "offline": False, "empty": True, "observations": []}

        params: dict[str, str] = {
            "format": "json",
            "query": trimmed,
            "project": eff_project,
            "limit": str(max(1, min(limit, 50))),
        }
        if obs_type and obs_type.strip():
            params["obs_type"] = obs_type.strip()
        if result_type and result_type.strip():
            params["type"] = result_type.strip()

        qs = urllib.parse.urlencode(params)
        res = self._request_json("GET", f"/api/search?{qs}", include_auth=True)
        if not res["ok"]:
            return {**res, "observations": []}

        payload = res["data"]
        if isinstance(payload, Mapping) and payload.get("isError") is True:
            return {"ok": False, "offline": False, "is_error": True, "observations": []}

        raw_rows: Sequence[Any] = []
        if isinstance(payload, list):
            raw_rows = payload
        elif isinstance(payload, Mapping):
            candidate = (
                payload.get("observations") or payload.get("results") or payload.get("items")
            )
            if isinstance(candidate, list):
                raw_rows = candidate

        rows = filter_project_rows(raw_rows, eff_project)
        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "observations": rows,
        }

    def semantic_context(
        self,
        query: str,
        *,
        limit: int = 10,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Query ``POST /api/context/semantic`` for ``>= 20`` chars; fallback otherwise."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {
                "ok": False,
                "offline": False,
                "error": proj_err,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        trimmed = (query or "").strip()
        if not trimmed:
            return {
                "ok": True,
                "offline": False,
                "empty": True,
                "context": "",
                "count": 0,
                "observations": [],
                "observation_ids": [],
            }

        if len(trimmed) < SEMANTIC_MIN_QUERY_CHARS:
            fallback = self.search(trimmed, limit=limit, project=eff_project)
            return {
                **fallback,
                "fallback": "search",
                "context": "",
                "count": len(fallback.get("observations", [])),
                "observation_ids": [
                    int(r["id"])
                    for r in fallback.get("observations", [])
                    if isinstance(r.get("id"), int)
                ],
            }

        res = self._request_json(
            "POST",
            "/api/context/semantic",
            body={
                "q": trimmed,
                "project": eff_project,
                "limit": max(1, min(limit, 50)),
            },
            include_auth=True,
        )
        if not res["ok"]:
            fallback = self.search(trimmed, limit=limit, project=eff_project)
            return {
                **fallback,
                "fallback": "search",
                "semantic_error": res.get("error"),
                "context": "",
                "count": len(fallback.get("observations", [])),
                "observation_ids": [
                    int(r["id"])
                    for r in fallback.get("observations", [])
                    if isinstance(r.get("id"), int)
                ],
            }

        payload = res["data"]
        if not isinstance(payload, Mapping) or payload.get("isError") is True:
            fallback = self.search(trimmed, limit=limit, project=eff_project)
            return {
                **fallback,
                "fallback": "search",
                "context": "",
                "count": len(fallback.get("observations", [])),
                "observation_ids": [],
            }

        context_text = str(payload.get("context") or "")
        raw_count = payload.get("count")
        count = raw_count if isinstance(raw_count, int) and not isinstance(raw_count, bool) else 0
        raw_obs = payload.get("observations")
        rows = filter_project_rows(raw_obs, eff_project) if isinstance(raw_obs, list) else []
        extracted_ids = _extract_observation_ids(context_text)
        for row in rows:
            row_id = row.get("id")
            if isinstance(row_id, int) and row_id > 0 and row_id not in extracted_ids:
                extracted_ids.append(row_id)

        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "context": context_text,
            "count": count,
            "observations": rows,
            "observation_ids": extracted_ids,
        }

    @staticmethod
    def _extract_timeline_payload(
        payload: Any,
        eff_project: str,
    ) -> tuple[list[dict[str, Any]], list[int]]:
        rows: list[dict[str, Any]] = []
        obs_ids: list[int] = []
        if isinstance(payload, str):
            return rows, _extract_observation_ids(payload)
        if not isinstance(payload, Mapping):
            return rows, obs_ids

        raw_obs = payload.get("observations") or payload.get("items")
        if isinstance(raw_obs, list):
            rows = filter_project_rows(raw_obs, eff_project)
            for row in rows:
                row_id = row.get("id")
                if isinstance(row_id, int) and row_id > 0 and row_id not in obs_ids:
                    obs_ids.append(row_id)
        for text_chunk in _iter_timeline_texts(payload):
            for oid in _extract_observation_ids(text_chunk):
                if oid not in obs_ids:
                    obs_ids.append(oid)
        return rows, obs_ids

    def timeline(
        self,
        *,
        anchor: int | None = None,
        query: str | None = None,
        depth_before: int = 3,
        depth_after: int = 3,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Call ``GET /api/timeline`` enforcing ``anchor`` XOR ``query``."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {
                "ok": False,
                "offline": False,
                "error": proj_err,
                "observations": [],
                "observation_ids": [],
            }

        has_anchor = anchor is not None and not isinstance(anchor, bool) and anchor > 0
        trimmed_query = (query or "").strip() if query is not None else ""
        if has_anchor == bool(trimmed_query):
            return {
                "ok": False,
                "offline": False,
                "error": "anchor_xor_query_required",
                "observations": [],
                "observation_ids": [],
            }

        params: dict[str, str] = {
            "project": eff_project,
            "depth_before": str(max(0, min(depth_before, 20))),
            "depth_after": str(max(0, min(depth_after, 20))),
        }
        if has_anchor and anchor is not None:
            params["anchor"] = str(anchor)
        else:
            params["query"] = trimmed_query

        qs = urllib.parse.urlencode(params)
        res = self._request_json("GET", f"/api/timeline?{qs}", include_auth=True)
        if not res["ok"]:
            return {**res, "observations": [], "observation_ids": []}

        payload = res["data"]
        if isinstance(payload, Mapping) and payload.get("isError") is True:
            return {
                "ok": False,
                "offline": False,
                "is_error": True,
                "error": "timeline_error",
                "observations": [],
                "observation_ids": [],
            }

        rows, obs_ids = self._extract_timeline_payload(payload, eff_project)
        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "observations": rows,
            "observation_ids": obs_ids,
        }

    def get_observations(
        self,
        ids: Sequence[int],
        *,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Call ``POST /api/observations/batch`` with ``countAccess: false``."""
        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {"ok": False, "offline": False, "error": proj_err, "observations": []}

        clean_ids = [i for i in ids if isinstance(i, int) and not isinstance(i, bool) and i > 0]
        if not clean_ids:
            return {"ok": True, "offline": False, "empty": True, "observations": []}

        res = self._request_json(
            "POST",
            "/api/observations/batch",
            body={"ids": clean_ids, "project": eff_project, "countAccess": False},
            include_auth=True,
        )
        if not res["ok"]:
            return {**res, "observations": []}

        payload = res["data"]
        if isinstance(payload, Mapping) and payload.get("isError") is True:
            return {"ok": False, "offline": False, "is_error": True, "observations": []}

        raw_rows: Sequence[Any] = []
        if isinstance(payload, list):
            raw_rows = payload
        elif isinstance(payload, Mapping):
            candidate = (
                payload.get("observations") or payload.get("items") or payload.get("results")
            )
            if isinstance(candidate, list):
                raw_rows = candidate

        rows = filter_project_rows(raw_rows, eff_project)
        return {
            "ok": True,
            "offline": False,
            "project": eff_project,
            "observations": rows,
        }

    def _prepare_save_body(
        self,
        text: str,
        title: str,
        obs_type: str,
        metadata: Mapping[str, Any] | None,
        eff_project: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        clean_text, text_res = _scrub_and_redact_text(
            text or "",
            max_scan_chars=self.config.max_scan_chars,
            max_passes=self.config.max_scrub_passes,
        )
        if text_res.truncated or text_res.pass_exhausted:
            return None, {
                "ok": False,
                "saved": False,
                "offline": False,
                "truncated": text_res.truncated,
                "pass_exhausted": text_res.pass_exhausted,
                "error": "private_scan_refused",
            }
        if not clean_text.strip():
            return None, {
                "ok": False,
                "saved": False,
                "offline": False,
                "error": "empty_after_redaction",
            }

        clean_title, title_res = _scrub_and_redact_text(
            title or "",
            max_scan_chars=self.config.max_scan_chars,
            max_passes=self.config.max_scrub_passes,
        )
        clean_meta, meta_aborted = redact_metadata(
            metadata,
            max_scan_chars=self.config.max_scan_chars,
            max_passes=self.config.max_scrub_passes,
        )
        if title_res.truncated or title_res.pass_exhausted or meta_aborted:
            return None, {
                "ok": False,
                "saved": False,
                "offline": False,
                "truncated": title_res.truncated or meta_aborted,
                "pass_exhausted": title_res.pass_exhausted,
                "error": "private_scan_refused",
            }

        body: dict[str, Any] = {
            "text": clean_text.strip(),
            "title": clean_title.strip(),
            "type": obs_type.strip() or "discovery",
            "project": eff_project,
        }
        if clean_meta:
            body["metadata"] = clean_meta
        return body, None

    def save_memory(
        self,
        text: str,
        *,
        title: str = "",
        obs_type: str = "discovery",
        metadata: Mapping[str, Any] | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Opt-in ``POST /api/memory/save`` with pre-flight scrubbing and redaction."""
        if not self.config.enabled:
            return {"ok": False, "saved": False, "offline": False, "error": "disabled"}
        if not self.config.allow_save:
            return {"ok": False, "saved": False, "offline": False, "error": "save_disabled"}

        eff_project, proj_err = self._effective_project(project)
        if proj_err is not None or eff_project is None:
            return {"ok": False, "saved": False, "offline": False, "error": proj_err}

        body, prep_err = self._prepare_save_body(text, title, obs_type, metadata, eff_project)
        if prep_err is not None or body is None:
            return prep_err or {
                "ok": False,
                "saved": False,
                "offline": False,
                "error": "invalid_payload",
            }

        res = self._request_json("POST", "/api/memory/save", body=body, include_auth=True)
        return self._interpret_save_response(res, eff_project)

    @staticmethod
    def _interpret_save_response(res: dict[str, Any], eff_project: str) -> dict[str, Any]:
        if not res["ok"]:
            return {**res, "saved": False}

        payload = res["data"]
        refused = isinstance(payload, Mapping) and (
            payload.get("success") is False
            or payload.get("saved") is False
            or payload.get("ok") is False
            or payload.get("isError") is True
        )
        if refused:
            return {
                "ok": False,
                "saved": False,
                "offline": False,
                "status": res["status"],
                "error": str(payload.get("error") or "save_refused"),
            }
        return {
            "ok": True,
            "saved": True,
            "offline": False,
            "status": res["status"],
            "project": eff_project,
            "response": dict(payload) if isinstance(payload, Mapping) else {},
        }

    def recall(
        self,
        query: str,
        *,
        limit: int = 5,
        depth_before: int = 2,
        depth_after: int = 2,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Run the 3-step progressive disclosure workflow (semantic/search -> timeline -> batch)."""
        sem = self.semantic_context(query, limit=limit, project=project)
        if not sem.get("ok"):
            return sem

        ids: list[int] = list(sem.get("observation_ids", []))
        if not ids:
            tl = self.timeline(
                query=query,
                depth_before=depth_before,
                depth_after=depth_after,
                project=project,
            )
            if tl.get("ok"):
                ids = list(tl.get("observation_ids", []))

        if not ids:
            return {
                "ok": True,
                "offline": False,
                "context": sem.get("context", ""),
                "observations": sem.get("observations", []),
            }

        batch = self.get_observations(ids[:limit], project=project)
        if not batch.get("ok"):
            return {**batch, "context": sem.get("context", "")}
        return {
            "ok": True,
            "offline": False,
            "context": sem.get("context", ""),
            "observations": batch.get("observations", []),
        }

    # ------------------------------------------------------------------
    # Async wrappers for ductor's asyncio runtime
    # ------------------------------------------------------------------

    async def ahealth(self) -> dict[str, Any]:
        return await asyncio.to_thread(self.health)

    async def asearch(
        self,
        query: str,
        *,
        limit: int = 10,
        obs_type: str | None = None,
        result_type: str | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self.search,
            query,
            limit=limit,
            obs_type=obs_type,
            result_type=result_type,
            project=project,
        )

    async def asemantic_context(
        self,
        query: str,
        *,
        limit: int = 10,
        project: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self.semantic_context,
            query,
            limit=limit,
            project=project,
        )

    async def atimeline(
        self,
        *,
        anchor: int | None = None,
        query: str | None = None,
        depth_before: int = 3,
        depth_after: int = 3,
        project: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self.timeline,
            anchor=anchor,
            query=query,
            depth_before=depth_before,
            depth_after=depth_after,
            project=project,
        )

    async def aget_observations(
        self,
        ids: Sequence[int],
        *,
        project: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self.get_observations, ids, project=project)

    async def asave_memory(
        self,
        text: str,
        *,
        title: str = "",
        obs_type: str = "discovery",
        metadata: Mapping[str, Any] | None = None,
        project: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self.save_memory,
            text,
            title=title,
            obs_type=obs_type,
            metadata=metadata,
            project=project,
        )

    async def arecall(
        self,
        query: str,
        *,
        limit: int = 5,
        depth_before: int = 2,
        depth_after: int = 2,
        project: str | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self.recall,
            query,
            limit=limit,
            depth_before=depth_before,
            depth_after=depth_after,
            project=project,
        )


__all__ = [
    "DEFAULT_WORKER_URL",
    "HOSTED_MCP_URL",
    "HOSTED_OAUTH_REGISTER_URL",
    "LOCAL_MCP_COMMAND",
    "MAX_RESPONSE_BYTES",
    "SEMANTIC_MIN_QUERY_CHARS",
    "USER_AGENT",
    "ClaudeMemClient",
    "ClaudeMemConfig",
    "ScrubResult",
    "build_mcp_preset",
    "derive_project_id",
    "filter_project_rows",
    "is_loopback_host",
    "redact_metadata",
    "redact_secrets",
    "resolve_config",
    "scrub_private_tags",
    "strip_private_tags",
    "validate_project",
    "validate_worker_url",
]
