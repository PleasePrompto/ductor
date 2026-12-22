"""Operator choices for Telegram forum projects, isolated from project contents."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import TYPE_CHECKING

from ductor_bot.errors import WorkspaceError
from ductor_bot.infra.json_store import atomic_json_save, load_json

if TYPE_CHECKING:
    from ductor_bot.config import AgentConfig
    from ductor_bot.session.key import SessionKey
    from ductor_bot.session.manager import SessionManager
    from ductor_bot.workspace.paths import DuctorPaths


def _approved_directory(value: str) -> str | None:
    try:
        path = Path(value).expanduser()
        if path.is_absolute() and path.is_dir() and path.resolve(strict=True) == path:
            return str(path)
    except (OSError, RuntimeError):
        return None
    return None


class TopicProjects:
    """Persist exact choices. A topic title or a saved path never grants access."""

    def __init__(self, config: AgentConfig, paths: DuctorPaths, sessions: SessionManager) -> None:
        self._config = config
        self._paths = paths
        self._sessions = sessions
        self._reserved = {topic.chat_id for topic in config.managed_topics}

    def applies(self, key: SessionKey) -> bool:
        return bool(
            self._config.project_picker_enabled
            and key.transport == "tg"
            and key.chat_id < 0
            and key.chat_id in self._config.allowed_group_ids
            and key.chat_id not in self._reserved
            and key.topic_id is not None
            and key.topic_id > 1
        )

    def _file(self, key: SessionKey) -> Path:
        return self._paths.config_dir / "topic_projects" / f"{key.chat_id}_{key.topic_id}.json"

    def choices(self, key: SessionKey) -> dict[str, str]:
        """Only show configured labels and the exact mapping for this topic."""
        if not self.applies(key):
            return {}
        exact = f"{key.chat_id}:{key.topic_id}"
        choices = {"": str(self._paths.workspace)}
        for alias, raw in self._config.project_roots.items():
            if alias != exact and (
                alias.isdigit() or not re.fullmatch(r"[\w][\w .-]{0,47}", alias)
            ):
                continue
            if directory := _approved_directory(raw):
                choices[alias] = directory
        return choices

    def resolve(self, key: SessionKey) -> str | None:
        """Resolve the current selection, asking again if the catalogue changed."""
        if not self.applies(key):
            return None
        file = self._file(key)
        if not file.exists():
            return _approved_directory(
                self._config.project_roots.get(f"{key.chat_id}:{key.topic_id}", "")
            )
        saved = load_json(file)
        if not isinstance(saved, dict) or not isinstance(saved.get("alias"), str):
            return None
        directory = self.choices(key).get(saved["alias"])
        return directory if directory == saved.get("directory") else None

    async def choose(self, key: SessionKey, alias: str, directory: str) -> None:
        """Revalidate the menu snapshot and detach every provider from the old project."""
        if self.choices(key).get(alias) != directory:
            raise WorkspaceError("Project selection unavailable")
        if self.resolve(key) != directory:
            await self._sessions.reset_project_sessions(key)
        await asyncio.to_thread(
            atomic_json_save, self._file(key), {"alias": alias, "directory": directory}
        )
