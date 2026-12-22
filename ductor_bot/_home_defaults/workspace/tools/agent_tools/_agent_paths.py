"""Portable sub-agent paths shared by the bot and its standalone agent tools."""

from __future__ import annotations

import json
import ntpath
import os
import sys
import tempfile
from pathlib import Path, PureWindowsPath


def is_agent_name(name: str) -> bool:
    """Keep the supplied name as one printable directory component on all hosts."""
    if (
        not name
        or not name.isprintable()
        or name.strip() != name
        or name.endswith(".")
        or any(char in name for char in '/\\:*?"<>|')
        or len(name.encode("utf-8")) > 255
    ):
        return False
    if sys.version_info >= (3, 13):
        return not ntpath.isreserved(name)
    return not PureWindowsPath(name).is_reserved()


def check_agent_home(home: Path) -> None:
    """Reject redirected directories before writing managed configuration or tools."""
    try:
        # The main Ductor home itself can be relocated by its owner.
        expected = home.parent.parent.resolve() / home.parent.name / home.name
        for directory in (expected, expected / "workspace", expected / "config"):
            if directory.resolve() != directory or (directory.exists() and not directory.is_dir()):
                raise ValueError("Invalid or redirected sub-agent home")
    except (OSError, RuntimeError) as exc:
        raise ValueError("Cannot verify the sub-agent home") from exc


def agents_path() -> Path:
    """Use the main registry even from a tool in a sub-agent workspace."""
    home = Path(os.environ.get("DUCTOR_HOME", "~/.ductor")).expanduser().resolve()
    if home.parent.name == "agents" and os.environ.get("DUCTOR_AGENT_NAME") != "main":
        home = home.parent.parent
    return home / "agents.json"


def load_agents(path: Path) -> list[dict[str, object]]:
    """Stop standalone edits on malformed data or a redirected registry."""
    if path.is_symlink():
        sys.exit("Error: Invalid registry path.")
    if not path.exists():
        return []
    try:
        agents = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        sys.exit("Error: Cannot read agents.json.")
    if not isinstance(agents, list) or not all(isinstance(a, dict) for a in agents):
        sys.exit("Error: Invalid agents.json.")
    return agents


def save_agents(path: Path, agents: list[dict[str, object]]) -> None:
    """Save credentials privately even when tools run outside Ductor's Python environment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp = Path(handle.name)
    try:
        with handle:
            json.dump(agents, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
