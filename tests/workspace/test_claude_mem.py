"""Offline loopback & security tests for ductor_bot.workspace.claude_mem."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self

import pytest

from ductor_bot.workspace.claude_mem import (
    HOSTED_MCP_URL,
    HOSTED_OAUTH_REGISTER_URL,
    LOCAL_MCP_COMMAND,
    MAX_RESPONSE_BYTES,
    USER_AGENT,
    ClaudeMemClient,
    ClaudeMemConfig,
    build_mcp_preset,
    derive_project_id,
    is_loopback_host,
    redact_metadata,
    redact_secrets,
    resolve_config,
    scrub_private_tags,
    strip_private_tags,
    validate_worker_url,
)


class _RecordedRequest:
    def __init__(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        self.method = method
        self.path = path
        self.headers = headers
        self.body = body


class _MockWorkerState:
    def __init__(self) -> None:
        self.requests: list[_RecordedRequest] = []
        self.handler: Any = None


def _start_mock_server() -> tuple[ThreadingHTTPServer, _MockWorkerState, str]:
    state = _MockWorkerState()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(length) if length > 0 else b""
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            state.requests.append(_RecordedRequest(method, self.path, hdrs, body))

            if state.handler is not None:
                status, extra_headers, raw_body = state.handler(method, self.path, hdrs, body)
            else:
                status, extra_headers, raw_body = 200, {}, b'{"ok": true}'

            self.send_response(status)
            for hk, hv in extra_headers.items():
                self.send_header(hk, hv)
            if raw_body is not None and "Content-Length" not in extra_headers:
                self.send_header("Content-Length", str(len(raw_body)))
            self.end_headers()
            if raw_body:
                self.wfile.write(raw_body)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, state, f"http://{host}:{port}"


@pytest.fixture
def mock_worker():
    server, state, base_url = _start_mock_server()
    try:
        yield base_url, state
    finally:
        server.shutdown()
        server.server_close()


def test_disabled_by_default_zero_http_calls(
    mock_worker: tuple[str, _MockWorkerState],
    tmp_path: Path,
) -> None:
    base_url, state = mock_worker
    cfg = resolve_config(workspace_dir=tmp_path, environ={})
    assert cfg.enabled is False
    assert cfg.allow_save is False
    assert cfg.allow_remote is False

    cfg.worker_url = base_url
    client = ClaudeMemClient(cfg)
    assert client.health()["error"] == "disabled"
    assert client.search("anything")["error"] == "disabled"
    assert client.semantic_context("a query longer than twenty chars")["error"] == "disabled"
    assert client.timeline(query="q")["error"] == "disabled"
    assert client.get_observations([1])["error"] == "disabled"
    assert client.save_memory("note")["error"] == "disabled"
    assert state.requests == []


def test_health_sends_zero_auth_headers_and_clean_user_agent(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker
    state.handler = lambda _m, _p, _h, _b: (200, {}, b'{"status": "ok"}')
    cfg = ClaudeMemConfig(
        enabled=True,
        worker_url=base_url,
        project="ductor-proj",
        token="secret-tok-123",
    )
    client = ClaudeMemClient(cfg)
    res = client.health()
    assert res["ok"] is True
    assert res["health"] == {"status": "ok"}
    assert len(state.requests) == 1
    req = state.requests[0]
    assert req.headers.get("user-agent") == USER_AGENT
    assert "authorization" not in req.headers
    assert "x-claude-mem-token" not in req.headers
    assert "origin" not in req.headers
    assert "referer" not in req.headers
    assert not any(k.startswith("sec-fetch-") for k in req.headers)


def test_authenticated_routes_send_both_token_headers(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker
    state.handler = lambda _m, _p, _h, _b: (
        200,
        {},
        json.dumps({"observations": [{"id": 1, "project": "p1", "title": "hit"}]}).encode(),
    )
    client = ClaudeMemClient(
        ClaudeMemConfig(enabled=True, worker_url=base_url, project="p1", token="tok-abc")
    )
    res = client.search("hit", obs_type="bugfix", result_type="observations")
    assert res["ok"] is True
    assert len(res["observations"]) == 1
    req = state.requests[0]
    assert req.headers.get("x-claude-mem-token") == "tok-abc"
    assert req.headers.get("authorization") == "Bearer tok-abc"
    assert "obs_type=bugfix" in req.path
    assert "type=observations" in req.path


def test_semantic_20_char_threshold_and_context_count_parsing(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker

    def _handler(
        _method: str, path: str, _hdrs: dict[str, str], _body: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        if path.startswith("/api/search"):
            return (
                200,
                {},
                json.dumps(
                    {
                        "observations": [
                            {"id": 10, "project": "proj-a", "title": "short match"},
                            {"id": 11, "project": "other-proj", "title": "leak"},
                        ]
                    }
                ).encode(),
            )
        if path == "/api/context/semantic":
            payload = {
                "context": (
                    "# User Prompt #99\n"
                    "See issue #42 in prose.\n"
                    "| #77 | 2026-12-26 | Real structural observation |\n"
                ),
                "count": 1,
            }
            return 200, {}, json.dumps(payload).encode()
        return 404, {}, b"{}"

    state.handler = _handler
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a"))

    blank = client.semantic_context("   ")
    assert blank["ok"] is True
    assert blank["empty"] is True
    assert state.requests == []

    # 19 chars -> must fall back to /api/search?format=json without hitting /api/context/semantic
    short_res = client.semantic_context("1234567890123456789")
    assert short_res["ok"] is True
    assert short_res["fallback"] == "search"
    assert [r["id"] for r in short_res["observations"]] == [10]
    assert state.requests[-1].path.startswith("/api/search?format=json")

    # 20 chars -> POST /api/context/semantic with {"q": ...} and parse {context, count}
    state.requests.clear()
    long_res = client.semantic_context("12345678901234567890")
    assert long_res["ok"] is True
    assert long_res["count"] == 1
    assert "Real structural observation" in long_res["context"]
    assert long_res["observation_ids"] == [77]
    assert state.requests[0].method == "POST"
    assert state.requests[0].path == "/api/context/semantic"
    sent = json.loads(state.requests[0].body.decode())
    assert sent["q"] == "12345678901234567890"


def test_semantic_failure_falls_back_to_search(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker

    def _handler(
        _method: str, path: str, _hdrs: dict[str, str], _body: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        if path == "/api/context/semantic":
            return 500, {}, b'{"error": "boom"}'
        return (
            200,
            {},
            json.dumps({"observations": [{"id": 5, "project": "proj-a"}]}).encode(),
        )

    state.handler = _handler
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a"))
    res = client.semantic_context("this query is definitely twenty chars or longer")
    assert res["ok"] is True
    assert res["fallback"] == "search"
    assert [r["id"] for r in res["observations"]] == [5]


def test_timeline_xor_is_error_and_id_parsing(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a"))

    both = client.timeline(anchor=1, query="q")
    assert both["ok"] is False
    assert both["error"] == "anchor_xor_query_required"
    neither = client.timeline()
    assert neither["ok"] is False
    assert state.requests == []

    # isError: true must fail closed before parsing any IDs
    state.handler = lambda _m, _p, _h, _b: (
        200,
        {},
        json.dumps(
            {
                "isError": True,
                "content": [{"type": "text", "text": "| #888 | should not parse |"}],
            }
        ).encode(),
    )
    err_res = client.timeline(anchor=50)
    assert err_res["ok"] is False
    assert err_res["is_error"] is True
    assert err_res["observation_ids"] == []

    # Valid timeline ignores User Prompt #<n> and inline prose #<n>, drops cross-project rows
    state.handler = lambda _m, _p, _h, _b: (
        200,
        {},
        json.dumps(
            {
                "observations": [
                    {"id": 101, "project": "proj-a"},
                    {"id": 102, "project": "other-proj"},
                    {"id": 103, "project": None},
                ],
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "## User Prompt #999\n"
                            "Investigated bug #404 and PR #555 inline.\n"
                            "| #201 | 2026-12-26 | Structural row |\n"
                            "### Observation #202: Structured heading\n"
                        ),
                    }
                ],
            }
        ).encode(),
    )
    ok_res = client.timeline(query="bug")
    assert ok_res["ok"] is True
    assert [r["id"] for r in ok_res["observations"]] == [101]
    assert ok_res["observation_ids"] == [101, 201, 202]


def test_observations_batch_sends_count_access_false_and_filters_project(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker
    state.handler = lambda _m, _p, _h, _b: (
        200,
        {},
        json.dumps(
            {
                "observations": [
                    {"id": 1, "project": "proj-a", "text": "ok"},
                    {"id": 2, "project": "proj-b", "text": "foreign"},
                    {"id": 3, "text": "missing project"},
                ]
            }
        ).encode(),
    )
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a"))
    res = client.get_observations([1, 2, 3])
    assert res["ok"] is True
    assert [r["id"] for r in res["observations"]] == [1]
    body = json.loads(state.requests[0].body.decode())
    assert body["countAccess"] is False


def test_save_memory_defaults_refusal_flags_and_redaction(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker
    client = ClaudeMemClient(
        ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a", allow_save=False)
    )
    assert client.save_memory("hello")["error"] == "save_disabled"
    assert state.requests == []

    client.config.allow_save = True
    # Empty after scrubbing -> 0 HTTP calls
    assert client.save_memory("<private>secret</private>   ")["error"] == "empty_after_redaction"
    assert state.requests == []

    # 2xx refusal body -> saved=False
    state.handler = lambda _m, _p, _h, _b: (200, {}, b'{"success": false, "error": "quota"}')
    refused = client.save_memory("valid note")
    assert refused["ok"] is False
    assert refused["saved"] is False
    assert refused["error"] == "quota"

    # Successful save scrubs <private>, redacts secrets & metadata keys/values
    state.handler = lambda _m, _p, _h, _b: (200, {}, b'{"success": true, "id": 42}')
    saved = client.save_memory(
        "keep <private>hidden</private> token Bearer abcdef123456 sk-proj-1234567890ab",
        title="Auth ghp_1234567890abcdef",
        metadata={
            "api_key": "AIzaSyA1234567890abcdefg",
            "note": "xoxb-1234567890-abcdef <private>secret</private>",
        },
    )
    assert saved["ok"] is True
    assert saved["saved"] is True
    posted = json.loads(state.requests[-1].body.decode())
    assert "hidden" not in posted["text"]
    assert "abcdef123456" not in posted["text"]
    assert "sk-proj-1234567890ab" not in posted["text"]
    assert "ghp_1234567890abcdef" not in posted["title"]
    assert posted["metadata"]["api_key"] == "[REDACTED]"
    assert "xoxb-1234567890-abcdef" not in posted["metadata"]["note"]
    assert "secret" not in posted["metadata"]["note"]


def test_private_scrubber_linear_time_quotes_reconstructed_and_caps(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker
    # Quoted attributes containing '>'
    assert strip_private_tags('a<private attr="x>y">secret</private>b') == "ab"
    assert strip_private_tags("a<private attr='1<2>3'>secret</private>b") == "ab"
    # Nested & unclosed to EOF
    assert strip_private_tags("a<private>outer <private>inner</private> tail") == "a"
    assert strip_private_tags("a<private attr='unclosed>tail") == "a"
    # Stray closer
    assert strip_private_tags("a</private>b") == "ab"
    # Reconstructed closer inside original outer scope cannot leak outer content
    assert (
        strip_private_tags("<private>outer </priv<private>x</private>ate> LEAK</private>ok") == "ok"
    )
    assert strip_private_tags("<private>outer </priv<private>x</private>ate> LEAK") == ""

    # Pass exhaustion fails closed
    exhausted = scrub_private_tags("ok <priv<private>x</private>ate>secret</private>", max_passes=1)
    assert exhausted.pass_exhausted is True
    assert exhausted.text == ""

    # Linear-time performance on 5,000 malformed <private  tokens (<250ms)
    malformed = "<private " * 5000 + "tail"
    t0 = time.monotonic()
    assert strip_private_tags(malformed) == ""
    assert (time.monotonic() - t0) < 0.25

    # Scan-cap refusal on save with 0 HTTP calls
    client = ClaudeMemClient(
        ClaudeMemConfig(
            enabled=True,
            allow_save=True,
            worker_url=base_url,
            project="proj-a",
            max_scan_chars=32,
        )
    )
    res = client.save_memory("x" * 64)
    assert res["ok"] is False
    assert res["saved"] is False
    assert res["truncated"] is True
    assert state.requests == []


def test_secret_redaction_and_metadata_patterns() -> None:
    sample = (
        "bearer tok123456 "
        "sk-ant-1234567890abcd "
        "github_pat_1234567890abcdef "
        "AKIAIOSFODNN7EXAMPLE "
        "-----BEGIN RSA PRIVATE KEY-----\nABC\n-----END RSA PRIVATE KEY-----"
    )
    redacted = redact_secrets(sample)
    for leak in (
        "tok123456",
        "sk-ant-1234567890abcd",
        "github_pat_1234567890abcdef",
        "AKIAIOSFODNN7EXAMPLE",
        "ABC",
    ):
        assert leak not in redacted

    meta, aborted = redact_metadata(
        {"Authorization": "Bearer xyz12345", "nested": [{"k": "AIzaSyA1234567890abcdefg"}]}
    )
    assert aborted is False
    assert meta["Authorization"] == "[REDACTED]"
    assert meta["nested"][0]["k"] == "[REDACTED]"


def test_url_revalidation_loopback_remote_and_project_lock(
    mock_worker: tuple[str, _MockWorkerState],
    tmp_path: Path,
) -> None:
    base_url, state = mock_worker
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("127.0.0.42") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("::ffff:127.0.0.1") is True
    assert is_loopback_host("192.168.1.5") is False
    assert is_loopback_host("2130706433") is False

    assert validate_worker_url("http://user:pass@127.0.0.1:37777")[1] == "invalid_worker_url"
    assert validate_worker_url("http://127.0.0.1:37777?x=1")[1] == "invalid_worker_url"
    assert validate_worker_url("http://127.0.0.1:37777\n")[1] == "invalid_worker_url"
    assert (
        validate_worker_url("http://example.com:37777", allow_remote=False)[1]
        == "remote_worker_disallowed"
    )
    assert (
        validate_worker_url("http://example.com:37777", allow_remote=True, has_token=True)[1]
        == "remote_https_required"
    )
    assert validate_worker_url("https://mem.example.com/", allow_remote=True, has_token=True) == (
        "https://mem.example.com",
        None,
    )

    # Post-init mutation bypass resistance
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a"))
    client.config.worker_url = "http://evil.example:37777"
    assert client.health()["error"] == "remote_worker_disallowed"
    assert state.requests == []

    # Project locking via CLAUDE_MEM_PROJECT cannot be overridden by caller
    locked_cfg = resolve_config(
        workspace_dir=tmp_path,
        environ={
            "CLAUDE_MEM_ENABLED": "1",
            "CLAUDE_MEM_PROJECT": "locked-proj",
            "CLAUDE_MEM_WORKER_URL": base_url,
        },
    )
    locked_client = ClaudeMemClient(locked_cfg)
    mismatch = locked_client.search("test", project="other-proj")
    assert mismatch["ok"] is False
    assert mismatch["error"] == "project_mismatch"
    assert state.requests == []

    # Whitespace CLAUDE_MEM_PROJECT fails closed
    bad_cfg = resolve_config(
        workspace_dir=tmp_path,
        environ={
            "CLAUDE_MEM_ENABLED": "1",
            "CLAUDE_MEM_PROJECT": "   ",
            "CLAUDE_MEM_WORKER_URL": base_url,
        },
    )
    assert ClaudeMemClient(bad_cfg).search("test")["error"] == "invalid_project"


def test_redirects_proxies_size_caps_and_json_limits(
    mock_worker: tuple[str, _MockWorkerState],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base_url, state = mock_worker
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="proj-a"))

    # Redirects must be blocked
    state.handler = lambda _m, _p, _h, _b: (302, {"Location": f"{base_url}/api/health"}, b"")
    redir = client.health()
    assert redir["ok"] is False
    assert redir["error"] == "redirect_blocked"

    # Env proxy ignored (ProxyHandler({}))
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    state.handler = lambda _m, _p, _h, _b: (200, {}, b'{"status": "ok"}')
    assert client.health()["ok"] is True

    # >1 MiB Content-Length refused
    state.handler = lambda _m, _p, _h, _b: (
        200,
        {"Content-Length": str(MAX_RESPONSE_BYTES + 1)},
        b"",
    )
    assert client.health()["error"] == "response_too_large"

    # Deeply nested JSON triggers RecursionError -> invalid_json
    deep = "[" * 100_000 + "]" * 100_000
    state.handler = lambda _m, _p, _h, _b: (200, {}, deep.encode())
    assert client.health()["error"] == "invalid_json"

    # >4,300-digit integer triggers ValueError -> invalid_json
    huge_int = ('{"n": ' + ("9" * 4500) + "}").encode()
    state.handler = lambda _m, _p, _h, _b: (200, {}, huge_int)
    assert client.health()["error"] == "invalid_json"


def test_truncated_stream_and_offline_degradation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _TruncatedResp:
        status = 200
        headers = {"Content-Length": "100"}

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return b'{"partial": true}'

    class _FakeOpener:
        def open(self, _req: object, timeout: float = 1.0) -> _TruncatedResp:
            return _TruncatedResp()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpener())
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, project="proj-a"))
    assert client.health()["error"] == "truncated_response"


def test_offline_worker_and_mcp_presets(tmp_path: Path) -> None:
    # Unbound port -> offline graceful degradation
    server, _, _ = _start_mock_server()
    _, dead_port = server.server_address
    server.shutdown()
    server.server_close()

    client = ClaudeMemClient(
        ClaudeMemConfig(
            enabled=True,
            worker_url=f"http://127.0.0.1:{dead_port}",
            project=derive_project_id(tmp_path),
            timeout_seconds=1.0,
        )
    )
    res = client.health()
    assert res["ok"] is False
    assert res["offline"] is True

    stdio = build_mcp_preset("stdio", project="my-proj")
    assert stdio["mcpServers"]["claude-mem"]["command"] == LOCAL_MCP_COMMAND[0]
    assert stdio["mcpServers"]["claude-mem"]["args"] == list(LOCAL_MCP_COMMAND[1:])
    assert stdio["mcpServers"]["claude-mem"]["env"]["CLAUDE_MEM_PROJECT"] == "my-proj"

    http_preset = build_mcp_preset("http")
    assert http_preset["mcpServers"]["claude-mem"]["url"] == HOSTED_MCP_URL
    assert (
        http_preset["mcpServers"]["claude-mem"]["oauth"]["registrationUrl"]
        == HOSTED_OAUTH_REGISTER_URL
    )


async def test_async_wrappers_and_recall_workflow(
    mock_worker: tuple[str, _MockWorkerState],
) -> None:
    base_url, state = mock_worker

    def _handler(
        _method: str, path: str, _hdrs: dict[str, str], _body: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        if path == "/api/context/semantic":
            return (
                200,
                {},
                json.dumps({"context": "| #7 | 2026-12-26 | match |", "count": 1}).encode(),
            )
        if path == "/api/observations/batch":
            return (
                200,
                {},
                json.dumps(
                    {"observations": [{"id": 7, "project": "p1", "title": "Detail"}]}
                ).encode(),
            )
        return 200, {}, b"{}"

    state.handler = _handler
    client = ClaudeMemClient(ClaudeMemConfig(enabled=True, worker_url=base_url, project="p1"))
    res = await client.arecall("a semantic query over twenty characters long")
    assert res["ok"] is True
    assert [r["id"] for r in res["observations"]] == [7]
