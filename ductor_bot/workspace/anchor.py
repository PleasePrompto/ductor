"""Resolve Ductor-owned references in instruction templates before inserting user text."""

from __future__ import annotations

import re
from pathlib import Path

_RELATIVE = re.compile(
    r"(?<![\w./\\{-])(?:memory_system|cron_tasks|user_tools|output_to_user|tools|skills)/"
)


def anchor_workspace_paths(template: str, workspace: Path | None) -> str:
    """Anchor known workspace directories without modifying absolute or nested paths."""
    if workspace is None:
        return template
    return _RELATIVE.sub(lambda match: f"{workspace.as_posix().rstrip('/')}/{match[0]}", template)
