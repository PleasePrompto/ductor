"""Shared HTTP helpers for task tool scripts."""

from __future__ import annotations

import json
import os
import sys
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit
from pathlib import Path


def detect_agent_name() -> str:
    """Detect the agent name from script path or env var.

    Sub-agent tools live at ``~/.ductor/agents/<name>/workspace/tools/task_tools/``.
    Main agent tools live at ``~/.ductor/workspace/tools/task_tools/``.
    The path is the most reliable source — env var is used as fallback.
    """
    # Derive from script path: .../agents/<name>/workspace/tools/task_tools/
    # Avoid .resolve() — it follows symlinks which could point to _home_defaults.
    script_dir = Path(os.path.abspath(__file__)).parent
    # Walk up: task_tools -> tools -> workspace -> <agent_home>
    workspace = script_dir.parent.parent
    if workspace.name == "workspace":
        agent_home = workspace.parent
        if agent_home.parent.name == "agents":
            return agent_home.name
    # Fallback to env var
    return os.environ.get("DUCTOR_AGENT_NAME", "main")


def get_api_url(path: str) -> str:
    """Build internal API URL from environment."""
    port = os.environ.get("DUCTOR_INTERAGENT_PORT", "8799")
    host = os.environ.get("DUCTOR_INTERAGENT_HOST", "127.0.0.1")
    return f"http://{host}:{port}{path}"


def _request(url: str, body: dict[str, object] | None, timeout: int) -> dict[str, object]:
    """Only send the supervisor token directly to a trusted local endpoint."""
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "host.docker.internal"}:
        sys.exit("Invalid internal API host.")
    home = Path(os.environ.get("DUCTOR_HOME", Path(os.path.abspath(__file__)).parents[3]))
    if home.parent.name == "agents":
        home = home.parent.parent
    try:
        token = (home / "config" / "internal.token").read_text(encoding="utf-8").strip()
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        connection = HTTPConnection(parsed.hostname, parsed.port, timeout=timeout)
        try:
            target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
            payload = json.dumps(body).encode() if body is not None else None
            connection.request("POST" if body is not None else "GET", target, payload, headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    sys.exit(f"Internal API returned HTTP {response.status}. Check the supervisor.")
                result = json.loads(response.read())
        finally:
            connection.close()
    except (OSError, HTTPException, ValueError, OverflowError):
        sys.exit("Cannot reach the internal API. Check that the ductor supervisor is running.")
    if not isinstance(result, dict):
        sys.exit("Unexpected response from the internal API.")
    return result


def post_json(url: str, body: dict[str, object], *, timeout: int = 300) -> dict[str, object]:
    return _request(url, body, timeout)


def get_json(url: str, *, timeout: int = 10) -> dict[str, object]:
    return _request(url, None, timeout)
