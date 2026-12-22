"""Consume every update in guest groups before the host bot's command and CLI paths."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, LinkPreviewOptions, Message, TelegramObject

from ductor_bot.i18n import t
from ductor_bot.messenger.telegram.dedup import DedupeCache
from ductor_bot.messenger.telegram.polling import ManagedReply
from ductor_bot.topic_worker import ask_worker

if TYPE_CHECKING:
    from aiogram import Bot

    from ductor_bot.config import AgentConfig, ManagedTopicConfig

logger = logging.getLogger(__name__)


class ManagedTopicMiddleware(BaseMiddleware):
    """Reserve each configured group completely, including its General topic."""

    def __init__(self, config: AgentConfig, bot: Bot, addressed: Callable[[Message], bool]) -> None:
        self._config = config
        self._bot = bot
        self._addressed = addressed
        self._groups = {topic.chat_id for topic in config.managed_topics}
        self._topics = {(topic.chat_id, topic.topic_id): topic for topic in config.managed_topics}
        self._locks = {topic.system_user: asyncio.Lock() for topic in config.managed_topics}
        self._dedup = DedupeCache()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if (
            isinstance(event, CallbackQuery)
            and event.message
            and event.message.chat.id in self._groups
        ):
            await event.answer()
            return None
        if not isinstance(event, Message) or event.chat.id not in self._groups:
            return await handler(event, data)

        topic = self._topics.get((event.chat.id, event.message_thread_id or 0))
        if topic and self._allowed(event, topic):
            await self._process(event, topic)
        return None

    def _allowed(self, message: Message, topic: ManagedTopicConfig) -> bool:
        return bool(
            message.chat.type == "supergroup"
            and message.is_topic_message
            and message.sender_chat is None
            and message.from_user
            and not message.from_user.is_bot
            and message.from_user.id in topic.allowed_user_ids
            and message.text
            and not message.text.lstrip().startswith("/")
            and (not self._config.group_mention_only or self._addressed(message))
            and not self._dedup.check(f"{message.chat.id}:{message.message_id}")
        )

    async def _process(self, message: Message, topic: ManagedTopicConfig) -> None:
        lock = self._locks[topic.system_user]
        if lock.locked():
            return
        async with lock:
            try:
                reply = await ask_worker(topic.system_user, message.text or "")
            except (OSError, ValueError):
                logger.warning("Managed topic worker unavailable")
                reply = t("managed_topic.unavailable")
            await self._bot(
                ManagedReply.model_validate(
                    {
                        "chat_id": topic.chat_id,
                        "message_thread_id": topic.topic_id,
                        "text": reply,
                        "parse_mode": None,
                        "link_preview_options": LinkPreviewOptions(is_disabled=True),
                    }
                )
            )
