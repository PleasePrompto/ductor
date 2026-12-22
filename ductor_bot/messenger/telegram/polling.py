"""Recover long polling after network changes without interrupting active sends."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.methods import GetChat, GetUpdates, LeaveChat, SendMessage
from aiohttp import TCPConnector

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from aiogram import Bot
    from aiogram.methods import TelegramMethod
    from aiogram.methods.base import TelegramType

    from ductor_bot.config import AgentConfig

logger = logging.getLogger(__name__)

# Ignore isolated timeouts. aiogram owns the backoff between attempts.
_POLL_FAILURE_LIMIT = 5


class ManagedReply(SendMessage):
    """Only direct, plain-text worker responses may be sent to a managed group."""


class TelegramSession(AiohttpSession):
    """Keep long polls on a separate connector so they can be reset independently."""

    def __init__(self, config: AgentConfig) -> None:
        super().__init__()
        self._managed_groups = {str(topic.chat_id) for topic in config.managed_topics}
        self._destinations = {str(uid) for uid in config.telegram_operator_ids}
        if self._destinations:
            self._destinations.update(
                str(chat_id)
                for chat_id in (*config.allowed_group_ids, *config.allowed_channel_ids)
                if chat_id < 0
            )
        self._polling: AiohttpSession | None = None
        self._failures = 0

    def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[TelegramType],
        timeout: int | None = None,
    ) -> Coroutine[Any, Any, TelegramType]:
        # Also cover scheduled work and notifications left over from older configurations.
        destination = getattr(method, "chat_id", None)
        if destination is not None and not isinstance(method, (GetChat, LeaveChat)):
            if self._destinations and str(destination) not in self._destinations:
                raise PermissionError("Telegram destination is outside the operator allowlist")
            if str(destination) in self._managed_groups and not isinstance(method, ManagedReply):
                raise PermissionError("Host delivery to a managed group is disabled")
        long_poll = isinstance(method, GetUpdates) and bool(method.timeout)
        if long_poll:
            return self._long_poll(bot, method, timeout)
        return super().make_request(bot, method, timeout)

    async def _long_poll(
        self, bot: Bot, method: TelegramMethod[TelegramType], request_timeout: int | None
    ) -> TelegramType:
        if self._polling is None:
            # Initializing the parent session can call close() on first use.
            await self.create_session()
            self._polling = AiohttpSession(api=self.api, timeout=self.timeout)
        try:
            result = await self._polling.make_request(bot, method, timeout=request_timeout)
        except TelegramNetworkError:
            self._failures += 1
            if self._failures >= _POLL_FAILURE_LIMIT:
                logger.warning(
                    "Refreshing Telegram polling connection after %d network failures",
                    self._failures,
                )
                self._failures = 0
                await self._polling.close()
                # aiogram caches DNS for up to an hour. Refresh the send path
                # too, but leave in-flight uploads and messages alone.
                connector = (await self.create_session()).connector
                if isinstance(connector, TCPConnector):
                    connector.clear_dns_cache()
            raise
        except TelegramAPIError:
            # Even a rejected request proves that Telegram is reachable.
            self._failures = 0
            raise
        self._failures = 0
        return result

    async def close(self) -> None:
        try:
            if self._polling is not None:
                await self._polling.close()
        finally:
            await super().close()
