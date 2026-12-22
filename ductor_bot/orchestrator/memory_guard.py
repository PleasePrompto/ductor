"""Byte limits for memory injected into fresh sessions."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from ductor_bot.i18n import t
from ductor_bot.infra.json_store import atomic_json_save, load_json
from ductor_bot.workspace.loader import read_mainmemory

if TYPE_CHECKING:
    from ductor_bot.config import AgentConfig
    from ductor_bot.workspace.paths import DuctorPaths

logger = logging.getLogger(__name__)

_WARNING_INTERVAL = 24 * 60 * 60
_NOTIFY_TIMEOUT = 3.0


class MemoryGuard:
    """One warning window per agent, independent of session and provider."""

    def __init__(self, paths: DuctorPaths) -> None:
        self._paths = paths
        self._lock = asyncio.Lock()
        self._last_warning: float | None = None
        self.notify: Callable[[int, str], Awaitable[None]] | None = None

    def _read_copy(self, limit: int) -> tuple[str, int]:
        path = self._paths.mainmemory_path
        try:
            size = path.stat().st_size
            if limit:
                with path.open("rb") as stream:
                    data = stream.read(min(limit, size))
                # A cut through a multi-byte code point drops that last fragment.
                return data.decode("utf-8", errors="ignore"), size
            return read_mainmemory(self._paths), size
        except FileNotFoundError:
            return "", 0
        except (OSError, UnicodeDecodeError):
            logger.warning("Cannot read MAINMEMORY.md for session")
            return "", 0

    async def read(self, config: AgentConfig) -> str:
        """Read only the copy sent to the CLI. Keep the on-disk file intact."""
        limits = config.memory_guard
        content, size = await asyncio.to_thread(self._read_copy, limits.max_inject_bytes)
        if limits.max_inject_bytes and size > limits.max_inject_bytes:
            logger.warning(
                "MAINMEMORY.md injection capped bytes=%d limit=%d", size, limits.max_inject_bytes
            )
        if limits.warn_bytes and size > limits.warn_bytes:
            await self._warn(config, size)
        return content

    async def _warn(self, config: AgentConfig, size: int) -> None:
        path = self._paths.memory_warning_path
        async with self._lock:
            now = time.time()
            if self._last_warning is None:
                try:
                    saved = await asyncio.to_thread(load_json, path)
                except UnicodeDecodeError:
                    logger.warning("Ignoring invalid memory warning timestamp")
                    saved = None
                last = saved.get("timestamp") if isinstance(saved, dict) else None
                if isinstance(last, (float, int)) and 0 < last <= now:
                    self._last_warning = float(last)
            if self._last_warning is not None and now - self._last_warning < _WARNING_INTERVAL:
                return
            logger.warning("MAINMEMORY.md exceeds the owner warning threshold bytes=%d", size)
            owners = getattr(config, "telegram_operator_ids", None) or config.allowed_user_ids
            if (
                self.notify is None
                or not owners
                or owners[0] <= 0
                or owners[0] not in config.allowed_user_ids
            ):
                return
            self._last_warning = now
            try:
                async with asyncio.timeout(_NOTIFY_TIMEOUT):
                    await self.notify(owners[0], t("memory.size_warning", size=size))
                await asyncio.to_thread(atomic_json_save, path, {"timestamp": now})
            except Exception as exc:
                # A notification failure must not discard the user's actual turn.
                logger.warning(
                    "Could not send or record memory warning cause=%s", type(exc).__name__
                )
