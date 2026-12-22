"""Read-only inventory of local skills. Never load plugin code or skill instructions."""

from __future__ import annotations

import json
import logging
import os
import re
import stat
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING

from ductor_bot.commands import get_bot_commands, get_multiagent_sub_commands
from ductor_bot.workspace.skill_sync import _cli_skill_dirs, parse_skill_frontmatter

if TYPE_CHECKING:
    from ductor_bot.config import AgentConfig
    from ductor_bot.workspace.paths import DuctorPaths

logger = logging.getLogger(__name__)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_MAX_PLUGINS = 128
_MAX_SKILLS = 512
_MAX_HEADER = 16_384
_MAX_SETTINGS = 524_288


@dataclass(frozen=True, slots=True)
class Skill:
    group: str
    command: str
    description: str
    manual: bool


def _read(path: Path, limit: int) -> str:
    """Read a bounded prefix. Do not follow symlinks, devices or pipes."""
    if path.resolve(strict=True) != path or not path.is_file():
        return ""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return ""
        return file.read(limit).decode("utf-8", errors="replace")


def _settings(path: Path, key: str) -> dict[str, object]:
    try:
        data = json.loads(_read(path, _MAX_SETTINGS))
    except (OSError, RuntimeError, ValueError):
        return {}
    values = data.get(key) if isinstance(data, dict) else None
    return values if isinstance(values, dict) else {}


def _plugin_dirs(home: Path) -> dict[str, Path]:
    """Accept only configured user plugins under their own versioned cache directory."""
    enabled = _settings(home / "settings.json", "enabledPlugins")
    installed = _settings(home / "plugins/installed_plugins.json", "plugins")
    roots: dict[str, Path] = {}
    for key, active in islice(enabled.items(), _MAX_PLUGINS):
        name, _, source = key.partition("@")
        if active is not True or not _NAME.fullmatch(name) or not _NAME.fullmatch(source):
            continue
        entries = installed.get(key)
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            continue
        entry = entries[0]
        path = entry.get("installPath")
        if entry.get("scope", "user") != "user" or not isinstance(path, str):
            continue
        location = Path(path)
        if location.parent != home / "plugins/cache" / source / name or location.name.startswith(
            "."
        ):
            continue
        roots[name] = location / "skills"
    return roots


def _entries(root: Path) -> list[Path]:
    try:
        if root.resolve(strict=True) != root or not root.is_dir():
            return []
        return sorted(islice(root.iterdir(), _MAX_SKILLS))
    except (OSError, RuntimeError):
        return []


def _read_skill(entry: Path, group: str, *, plugin: bool) -> Skill | None:
    if not _NAME.fullmatch(entry.name):
        return None
    try:
        text = _read(entry / "SKILL.md", _MAX_HEADER)
    except (OSError, RuntimeError):
        logger.debug("Skipping unavailable skill metadata")
        return None
    meta = parse_skill_frontmatter(text.splitlines())
    if not meta or meta["name"] != entry.name or meta.get("user-invocable", True) is not True:
        return None
    name = f"{group}:{entry.name}" if plugin else entry.name
    description = " ".join(str(meta["description"]).split())
    clean = "".join(c for c in description if c.isprintable())[:1200]
    return Skill(group, f"/{name}", clean, meta.get("disable-model-invocation") is True)


def _canonical_entry(entry: Path, group: str, paths: DuctorPaths) -> Path | None:
    if not entry.is_symlink():
        return entry
    if group == "ductor":
        bundled = paths.bundled_skills_dir / entry.name
        try:
            if entry.resolve(strict=True) == bundled:
                return bundled
        except (OSError, RuntimeError):
            return None
    return None


def load_catalog(paths: DuctorPaths, config: AgentConfig) -> list[Skill]:
    """Discover canonical skill directories once, ignoring cross-tool symlinks."""
    roots = {"ductor": paths.skills_dir}
    if config.skills.sync_enabled:
        enabled = frozenset(k for k, v in config.skills.sync.model_dump().items() if v)
        roots.update(_cli_skill_dirs(enabled))
        if "claude" in enabled and config.claude_account_dir:
            roots["claude"] = Path(config.claude_account_dir) / "skills"
    plugins = _plugin_dirs(roots["claude"].parent) if "claude" in roots else {}
    reserved = {"menu", "skills", "files", "account", "sessions", "start", "where", "leave"}
    reserved.update(cmd for cmd, _ in get_bot_commands() + get_multiagent_sub_commands())
    result: dict[str, Skill] = {}
    for plugin, sources in ((False, roots), (True, plugins)):
        for group, root in sources.items():
            for entry in _entries(root):
                if not plugin and entry.name.lower() in reserved:
                    continue
                source = _canonical_entry(entry, group, paths)
                if source is None:
                    continue
                skill = _read_skill(source, group, plugin=plugin)
                if skill:
                    result.setdefault(skill.command, skill)
                if len(result) >= _MAX_SKILLS:
                    return list(result.values())
    return list(result.values())
