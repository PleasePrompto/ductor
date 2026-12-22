"""Centralised loading of user-defined environment secrets from ``~/.ductor/.env``.

The file uses standard dotenv syntax::

    # Comment
    PPLX_API_KEY=sk-xxx
    DEEPSEEK_API_KEY=sk-yyy
    export MY_VAR="quoted value"

Values are injected into CLI subprocesses (host and Docker) but never
override variables that are already set in the environment.

The file is re-read automatically when its mtime changes, so edits take
effect on the next CLI invocation without a bot restart.
"""

from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

_cache: dict[str, str] | None = None
_cache_path: Path | None = None
_cache_mtime: float = 0.0


def _parse_dotenv(path: Path) -> dict[str, str]:
    """Parse a ``.env`` file into a ``{key: value}`` dict.

    Supports ``#`` comments, ``export`` prefix, single/double quotes.
    """
    result: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return result

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").strip()
        key, sep, value = line.partition("=")
        if sep != "=":
            continue
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        # Strip matching quotes.
        if len(value) >= 2 and value[0] in {'"', "'"} and value[-1] == value[0]:
            value = value[1:-1]
        else:
            # Remove inline comment (unquoted values only).
            value = value.split("#", 1)[0].strip()
        result[key] = value

    return result


def _current_mtime(path: Path) -> float:
    """Return mtime of *path*, or ``0.0`` if the file does not exist."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def load_env_secrets(env_file: Path) -> dict[str, str]:
    """Load secrets from *env_file*, re-reading when the file changes.

    Uses mtime-based cache invalidation so edits to ``.env`` take effect
    on the next CLI invocation without a bot restart.
    """
    global _cache, _cache_path, _cache_mtime  # noqa: PLW0603

    mtime = _current_mtime(env_file)

    # Cache hit: same path and file unchanged.
    if _cache is not None and _cache_path == env_file and mtime == _cache_mtime:
        return _cache

    # File missing or deleted.
    if mtime == 0.0:
        if _cache_mtime != 0.0 and _cache_path == env_file:
            logger.info("Env file removed: %s", env_file)
        _cache = {}
        _cache_path = env_file
        _cache_mtime = 0.0
        return _cache

    # (Re-)parse.
    _cache = _parse_dotenv(env_file)
    _cache_path = env_file
    _cache_mtime = mtime
    if _cache:
        logger.info("Loaded %d secret(s) from %s", len(_cache), env_file)
    return _cache


def clear_cache() -> None:
    """Reset the cached secrets (for tests)."""
    global _cache, _cache_path, _cache_mtime  # noqa: PLW0603
    _cache = None
    _cache_path = None
    _cache_mtime = 0.0


def clear_inherited_routing(env: dict[str, str]) -> None:
    """Only the current invocation can assign a conversation or parent task."""
    for key in ("DUCTOR_CHAT_ID", "DUCTOR_TOPIC_ID", "DUCTOR_TASK_ID", "DUCTOR_PARENT_PROMPT"):
        env.pop(key, None)


@contextmanager
def docker_env_file(
    env_file: Path, overrides: Mapping[str, str] | None = None
) -> Iterator[list[str]]:
    """Pass container variables privately without changing the Docker client's environment."""
    values = {k: v for k, v in load_env_secrets(env_file).items() if k not in os.environ}
    if overrides:
        values.update(overrides)
    clear_inherited_routing(values)
    if not values:
        yield []
        return

    # Serialize the already parsed dotenv values. Passing the original file
    # directly would change handling of quoted values, comments and precedence.
    with tempfile.TemporaryDirectory(prefix="ductor-env-") as directory:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=directory, delete=False
        ) as stream:
            for key, value in values.items():
                if (
                    not key
                    or key.startswith("#")
                    or "=" in key
                    or any(char.isspace() for char in key)
                    or "\x00" in key
                    or any(char in value for char in "\r\n\x00")
                ):
                    msg = "Invalid Docker environment variable. Use one key and value per line."
                    raise ValueError(msg)
                stream.write(f"{key}={value}\n")
        # Close before the Docker client opens it (required on Windows).
        yield ["--env-file", stream.name]
