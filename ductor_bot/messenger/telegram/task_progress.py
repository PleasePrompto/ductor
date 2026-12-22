"""Optional Telegram status for long-running tasks. Never publish worker output."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from aiogram.exceptions import TelegramAPIError

from ductor_bot.i18n import t

if TYPE_CHECKING:
    from ductor_bot.messenger.telegram.app import TelegramBot

logger = logging.getLogger(__name__)

_Target = tuple[int, int | None]


class TaskProgress:
    """Edit a single count and timer per authorized private chat and topic."""

    def __init__(self, bot: TelegramBot) -> None:
        self._bot = bot
        self._messages: dict[_Target, int] = {}

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self._bot._config.tasks.progress_interval_seconds)
            await self.refresh()

    async def refresh(self) -> None:
        config = self._bot._config
        hub = self._bot._orch.task_hub
        if not hub or not config.tasks.progress_updates or config.transports != ["telegram"]:
            return
        now = time.time()
        running: dict[_Target, list[int]] = {}
        for entry in hub.registry.list_all(parent_agent=self._bot._agent_name):
            if (
                entry.status != "running"
                or entry.chat_id <= 0
                or entry.chat_id not in config.allowed_user_ids
            ):
                continue
            if config.telegram_operator_ids and entry.chat_id not in config.telegram_operator_ids:
                continue
            age = int(now - entry.created_at)
            running.setdefault((entry.chat_id, entry.thread_id), []).append(age)
        for target in running.keys() | self._messages.keys():
            ages = running.get(target, [])
            try:
                if not ages:
                    await self._bot.bot_instance.delete_message(
                        chat_id=target[0], message_id=self._messages.pop(target)
                    )
                elif max(ages) >= config.tasks.progress_interval_seconds:
                    await self._update(target, len(ages), max(ages))
            except TelegramAPIError as exc:
                logger.warning("Task status update failed cause=%s", type(exc).__name__)

    async def _update(self, target: _Target, count: int, elapsed: int) -> None:
        chat_id, topic_id = target
        text = f"⏳ {t('tasks.summary_running', count=count)} · {elapsed // 60}:{elapsed % 60:02d}"
        if target in self._messages:
            await self._bot.bot_instance.edit_message_text(
                text=text, chat_id=chat_id, message_id=self._messages[target], parse_mode=None
            )
            return
        message = await self._bot.bot_instance.send_message(
            chat_id=chat_id,
            text=text,
            message_thread_id=topic_id,
            parse_mode=None,
            disable_notification=True,
        )
        self._messages[target] = message.message_id
