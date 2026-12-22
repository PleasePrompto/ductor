"""Operator-controlled project and Claude persona selection before dispatching ordinary Telegram requests."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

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
from ductor_bot.messenger.telegram.permissions import is_private_operator
from ductor_bot.messenger.telegram.topic import get_session_key

if TYPE_CHECKING:
    from ductor_bot.messenger.telegram.app import TelegramBot
    from ductor_bot.session.key import SessionKey

logger = logging.getLogger(__name__)
_LIFETIME = 120
_PAGE_SIZE = 8
_Kind = Literal["project", "persona"]


@dataclass(slots=True)
class _Selection:
    kind: _Kind
    user_id: int
    message_id: int
    held: Message | None
    choices: dict[str, str]
    tokens: dict[str, str | int]

    @property
    def empty_label(self) -> str:
        return t("project.workspace") if self.kind == "project" else t("persona.none")

    def keyboard(self, page: int = 0) -> InlineKeyboardMarkup:
        self.tokens.clear()

        def button(label: str, action: str | int) -> InlineKeyboardButton:
            token = f"{self.kind}:" + secrets.token_urlsafe(12)
            self.tokens[token] = action
            return InlineKeyboardButton(text=label, callback_data=token)

        start = page * _PAGE_SIZE
        rows = [
            [button(alias or self.empty_label, alias)]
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


class ConversationSetupMiddleware(BaseMiddleware):
    """Run after auth, mention filtering and the message's per-topic lock."""

    def __init__(self, bot: TelegramBot) -> None:
        self._bot = bot
        self._pending: dict[SessionKey, _Selection] = {}

    def _allowed(self, message: Message, user_id: int) -> bool:
        config = self._bot._config
        if message.sender_chat is not None:
            return False
        if message.chat.type == "private":
            return is_private_operator(
                config,
                agent_name=self._bot._agent_name,
                user_id=user_id,
                chat_id=message.chat.id,
                chat_type=message.chat.type,
            )
        return (
            self._bot._agent_name == "main"
            and message.chat.type in ("group", "supergroup")
            and message.chat.id in config.allowed_group_ids
            and user_id in config.telegram_operator_ids
            and user_id in config.allowed_user_ids
        )

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, CallbackQuery) and (event.data or "").startswith(
            ("project:", "persona:")
        ):
            await self._select(event)
            return None
        config = self._bot._config
        if (
            isinstance(event, Message)
            and (config.project_picker_enabled or config.personas)
            and await self._setup(event)
        ):
            return None
        return await handler(event, data)

    async def _setup(self, message: Message) -> bool:
        text = (message.text or "").strip()
        command = text.split(maxsplit=1)[0].partition("@")[0].lower() if text else ""
        requested_project = command in {"/folder", "/repo"}
        requested_persona = command == "/persona"
        explicit = requested_project or requested_persona
        if not message.from_user or not self._allowed(message, message.from_user.id):
            return explicit

        key = get_session_key(message)
        if command in {"/new", "/reset", "/stop"}:
            self._pending.pop(key, None)
        ordinary = not text.startswith("/") and (text or has_media(message))
        if not explicit and not ordinary:
            return False
        projects = self._bot._orch.topic_projects
        if projects.applies(key) and (
            requested_project or (ordinary and not projects.resolve(key))
        ):
            await self._ask("project", message, projects.choices(key), explicit)
            return True
        if self._bot._config.personas and (
            requested_persona or (ordinary and await self._bot._orch._sessions.needs_persona(key))
        ):
            await self._ask("persona", message, {"": "", **self._bot._config.personas}, explicit)
            return True
        return explicit

    async def _ask(
        self, kind: _Kind, message: Message, choices: dict[str, str], explicit: bool
    ) -> None:
        assert message.from_user
        key = get_session_key(message)
        selection = _Selection(
            kind, message.from_user.id, 0, None if explicit else message, choices, {}
        )
        menu = await message.answer(
            t(f"{kind}.choose"), reply_markup=selection.keyboard(), parse_mode=None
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
            await query.answer(t("setup.busy"))
            return
        async with lock:
            selection = self._pending.get(key)
            if (
                selection is None
                or selection.user_id != query.from_user.id
                or selection.message_id != message.message_id
                or query.data not in selection.tokens
            ):
                await query.answer(t("setup.expired"))
                return
            action = selection.tokens[query.data]
            if isinstance(action, int):
                await query.answer()
                await message.edit_reply_markup(reply_markup=selection.keyboard(action))
                return
            self._pending.pop(key)
            await query.answer()
            await self._apply(key, message, selection, action)

    async def _apply(
        self, key: SessionKey, message: Message, selection: _Selection, action: str
    ) -> None:
        try:
            if selection.kind == "project":
                await self._bot._orch.topic_projects.choose(key, action, selection.choices[action])
            else:
                await self._bot._orch._sessions.select_persona(key, action)
        except (OSError, WorkspaceError, ValueError):
            logger.warning("Cannot save conversation choice kind=%s", selection.kind)
            await message.edit_text(t(f"{selection.kind}.failed"), parse_mode=None)
            return
        await message.edit_text(
            t(f"{selection.kind}.selected", name=action or selection.empty_label), parse_mode=None
        )
        if selection.held and not await self._setup(selection.held):
            await self._bot._on_message(selection.held)
