"""Operator-only Claude profile selector for the private main bot chat."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from aiogram import BaseMiddleware
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from ductor_bot.i18n import t
from ductor_bot.messenger.telegram.permissions import is_private_operator

if TYPE_CHECKING:
    from aiogram.types import User

    from ductor_bot.config import AgentConfig

logger = logging.getLogger(__name__)
_LIFETIME = 120


class AccountMiddleware(BaseMiddleware):
    """Keep account commands and stale callbacks out of the conversation flow."""

    def __init__(
        self,
        config: AgentConfig,
        agent_name: str,
        switch: Callable[[str], Awaitable[bool]],
    ) -> None:
        self._config = config
        self._agent_name = agent_name
        self._switch = switch
        self._lock = asyncio.Lock()
        self._pending: dict[int, tuple[int, str, float]] = {}

    def _allowed(self, message: Message, actor: User) -> bool:
        if actor.is_bot or message.sender_chat is not None or not self._config.claude_accounts:
            return False
        return is_private_operator(
            self._config,
            agent_name=self._agent_name,
            user_id=actor.id,
            chat_id=message.chat.id,
            chat_type=message.chat.type,
        )

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message) and event.text:
            command = event.text.split(maxsplit=1)
            if command and command[0].partition("@")[0].lower() == "/account":
                await self.show_for(event, event.from_user)
                return None
        if isinstance(event, CallbackQuery) and (event.data or "").startswith("account:"):
            await self._select(event)
            return None
        return await handler(event, data)

    async def show_for(self, message: Message, actor: User | None) -> None:
        if not actor or not self._allowed(message, actor):
            return
        nonce = secrets.token_urlsafe(12)
        buttons = [
            [InlineKeyboardButton(text=alias, callback_data=f"account:{nonce}:{alias}")]
            for alias in self._config.claude_accounts
            if alias != self._config.claude_account
        ]
        sent = await message.answer(
            t("account.current", alias=self._config.claude_account),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None,
            parse_mode=None,
        )
        self._pending[message.chat.id] = (sent.message_id, nonce, time.monotonic() + _LIFETIME)

    async def _select(self, query: CallbackQuery) -> None:
        user_id, message = query.from_user.id, query.message
        if not isinstance(message, Message) or not self._allowed(message, query.from_user):
            await query.answer()
            return

        nonce, _, alias = (query.data or "").removeprefix("account:").partition(":")
        async with self._lock:
            pending = self._pending.get(user_id)
            if (
                pending is None
                or pending[:2] != (message.message_id, nonce)
                or time.monotonic() >= pending[2]
                or alias == self._config.claude_account
                or alias not in self._config.claude_accounts
            ):
                await query.answer(t("account.expired"))
                return
            self._pending.clear()
            await query.answer()
            try:
                changed = await self._switch(alias)
            except (OSError, ValueError):
                logger.warning("Cannot persist selected Claude profile")
                changed = False
            text = t("account.selected", alias=alias) if changed else t("account.failed")
            await message.edit_text(text, parse_mode=None)
