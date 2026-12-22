"""Resolve per-topic project roots to working directories.

The ``project_roots`` config maps a topic to a directory the CLI should run
in instead of the shared workspace. Keys are matched in priority order:

1. ``"<chat_id>:<topic_id>"`` — disambiguates equal topic ids across chats,
2. ``"<topic_id>"`` — plain topic id,
3. the human-readable topic name (as shown in Telegram).

Security note: topic NAMES are set by anyone with Telegram's "Manage Topics"
right, so in multi-admin groups a name key can be claimed by renaming an
unrelated topic. Prefer ``"<chat_id>:<topic_id>"`` keys for sensitive roots.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)


def resolve_project_root(
    roots: dict[str, str],
    *,
    chat_id: int,
    topic_id: int | None,
    topic_name: str | None,
) -> str | None:
    """Return the resolved project root for a topic, or ``None``.

    Exact and numeric keys take precedence over names. A missing path
    never redirects a configured topic to another project.

    Returns ``None`` when *roots* is empty, *topic_id* is ``None`` (general
    chat / no topic), or no candidate matches an existing directory.
    """
    if not roots or topic_id is None or (chat_id < 0 and topic_id <= 1):
        return None

    candidates = [f"{chat_id}:{topic_id}", str(topic_id)]
    if topic_name and not re.fullmatch(r"(?:-?\d+:)?\d+", topic_name):
        candidates.append(topic_name)

    for key in candidates:
        raw = roots.get(key)
        if raw is None:
            continue
        path = Path(raw).expanduser()
        if path.is_dir():
            resolved = str(path.resolve())
            logger.info("Matched configured project root")
            return resolved
        logger.warning("Configured project directory does not exist")
        return None
    return None
