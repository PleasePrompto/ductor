"""One-time topic project selection before dispatching ordinary Telegram requests."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from ductor_bot.errors import WorkspaceError
from ductor_bot.i18n import t
from ductor_bot.messenger.telegram.media import has_media
from ductor_bot.messenger.telegram.topic import get_session_key

if TYPE_CHECKING:
    from ductor_bot.messenger.telegram.app import TelegramBot
    from ductor_bot.session.key import SessionKey

logger = logging.getLogger(__name__)
_LIFETIME = 120
_PAGE_SIZE = 8


@dataclass(slots=True)
class _Selection:
    user_id: int
    message_id: int
    held: Message | None
    choices: dict[str, str]
    tokens: dict[str, str | int]

    def keyboard(self, page: int = 0) -> InlineKeyboardMarkup:
        self.tokens.clear()

        def button(label: str, action: str | int) -> InlineKeyboardButton:
            token = "project:" + secrets.token_urlsafe(12)
            self.tokens[token] = action
            return InlineKeyboardButton(text=label, callback_data=token)

        start = page * _PAGE_SIZE
        rows = [
            [button(alias or t("project.workspace"), alias)]
            for alias in list(self.choices)[start : start + _PAGE_SIZE]
        ]
        nav = []
        if page:
            nav.append(button("←", page - 1))
        if start + _PAGE_SIZE < len(self.choices):
            nav.append(button("→", page + 1))
        if nav:
            rows.append(nav)
        return InlineKeyboardMarkup(inline_keyboard=rows)


class ProjectMiddleware(BaseMiddleware):
    """Run after auth, mention filtering and the message's per-topic lock."""

    def __init__(self, bot: TelegramBot) -> None:
        self._bot = bot
        self._pending: dict[SessionKey, _Selection] = {}

    def _allowed(self, message: Message, user_id: int) -> bool:
        config = self._bot._config
        return (
            self._bot._agent_name == "main"
            and config.project_picker_enabled
            and message.chat.type == "supergroup"
            and message.sender_chat is None
            and user_id in config.telegram_operator_ids
            and user_id in config.allowed_user_ids
            and self._bot._orch.topic_projects.applies(get_session_key(message))
        )

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, CallbackQuery) and (event.data or "").startswith("project:"):
            await self._select(event)
            return None
        if isinstance(event, Message) and self._bot._config.project_picker_enabled:
            text = (event.text or "").strip()
            command = text.split(maxsplit=1)[0].partition("@")[0].lower() if text else ""
            explicit = command in {"/folder", "/repo"}
            if event.from_user and self._allowed(event, event.from_user.id):
                key = get_session_key(event)
                ordinary = not text.startswith("/") and (text or has_media(event))
                if explicit or (ordinary and not self._bot._orch.topic_projects.resolve(key)):
                    await self._ask(key, event, event.from_user.id, explicit)
                    return None
            if explicit:
                return None
        return await handler(event, data)

    async def _ask(self, key: SessionKey, message: Message, user_id: int, explicit: bool) -> None:
        selection = _Selection(
            user_id,
            0,
            None if explicit else message,
            self._bot._orch.topic_projects.choices(key),
            {},
        )
        menu = await message.answer(
            t("project.choose"), reply_markup=selection.keyboard(), parse_mode=None
        )
        selection.message_id = menu.message_id
        self._pending[key] = selection

        def expire() -> None:
            current = self._pending.get(key)
            if current and current.message_id == menu.message_id:
                self._pending.pop(key)

        asyncio.get_running_loop().call_later(_LIFETIME, expire)

    async def _select(self, query: CallbackQuery) -> None:
        message = query.message
        if not isinstance(message, Message) or not self._allowed(message, query.from_user.id):
            await query.answer()
            return
        key = get_session_key(message)
        lock = self._bot._sequential.get_lock(key.lock_key)
        if lock.locked() or self._bot._orch.process_registry.has_active(key.chat_id, key.topic_id):
            await query.answer(t("project.busy"))
            return
        async with lock:
            selection = self._pending.get(key)
            if (
                selection is None
                or selection.user_id != query.from_user.id
                or selection.message_id != message.message_id
                or query.data not in selection.tokens
            ):
                await query.answer(t("project.expired"))
                return
            action = selection.tokens[query.data]
            if isinstance(action, int):
                await query.answer()
                await message.edit_reply_markup(reply_markup=selection.keyboard(action))
                return
            self._pending.pop(key)
            await query.answer()
            try:
                await self._bot._orch.topic_projects.choose(key, action, selection.choices[action])
            except (OSError, WorkspaceError):
                logger.warning("Cannot bind topic to selected project")
                await message.edit_text(t("project.failed"), parse_mode=None)
                return
            await message.edit_text(
                t("project.selected", name=action or t("project.workspace")), parse_mode=None
            )
            if selection.held:
                await self._bot._on_message(selection.held)
