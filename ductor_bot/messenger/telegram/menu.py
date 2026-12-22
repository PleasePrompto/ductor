"""Telegram navigation, independent of free-form agent replies."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup

from ductor_bot.commands import get_bot_commands, get_multiagent_sub_commands
from ductor_bot.i18n import t
from ductor_bot.messenger.telegram.formatting import markdown_to_telegram_html
from ductor_bot.messenger.telegram.sender import SendRichOpts, send_rich
from ductor_bot.messenger.telegram.topic import get_session_key, get_thread_id

if TYPE_CHECKING:
    from aiogram.types import Message, User

    from ductor_bot.messenger.telegram.app import TelegramBot

logger = logging.getLogger(__name__)

MENU_PREFIX = "menu:"
CAPTION_LIMIT = 1024
GITHUB_URL = "https://github.com/PleasePrompto/ductor"
_ROWS = (
    ("model", "effort"),
    ("showfiles", "status"),
    ("sessions", "tasks"),
    ("cron", "help"),
)
_MENU_COMMANDS = frozenset(command for row in _ROWS for command in row)


def picker_commands() -> list[BotCommand]:
    """Keep /help and urgent commands visible, omit shortcuts available in the menu."""
    return [
        BotCommand(command="menu", description=t("menu.open")),
        *(
            BotCommand(command=name, description=label)
            for name, label in get_bot_commands()
            if name == "help" or name not in _MENU_COMMANDS
        ),
    ]


def _button(action: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=t(f"menu.{action}"), callback_data=MENU_PREFIX + action)


def menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            *[[_button(left), _button(right)] for left, right in _ROWS],
            [InlineKeyboardButton(text="GitHub", url=GITHUB_URL), _button("close")],
        ]
    )


def help_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_button("home"), _button("close")]])


def help_text() -> str:
    """The full reference stays available even if a command is hidden in the picker."""
    descriptions = dict(get_bot_commands() + get_multiagent_sub_commands())
    descriptions.update(
        files=descriptions["showfiles"],
        menu=t("menu.open"),
        start=t("menu.start"),
        sessions=t("menu.sessions"),
        where=t("menu.where"),
        leave=t("menu.leave"),
    )
    sections = (
        (
            "daily",
            ("menu", "new", "reset", "stop", "interrupt", "model", "effort", "status", "memory"),
        ),
        ("automation", ("session", "sessions", "tasks", "cron")),
        ("multiagent", ("agent_commands", "stop_all")),
        ("browse", ("files", "where", "leave", "info", "start", "help")),
        ("maintenance", ("diagnose", "upgrade", "restart")),
    )
    blocks = [t("help.header")]
    for category, commands in sections:
        lines = [f"**{t(f'help.cat_{category}')}**"]
        for cmd in commands:
            label = "/files · /showfiles" if cmd == "files" else f"/{cmd}"
            lines.append(f"{label} — {descriptions[cmd]}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


async def menu_text(bot: TelegramBot, message: Message) -> str:
    session = await bot._orch._sessions.get_active(get_session_key(message))
    target = session or bot.config
    current = t("model.current", model=target.model)
    return f"**ductor · {t('menu.home')}**\n{current}"


async def _edit_page(bot: TelegramBot, message: Message, action: str) -> None:
    text = help_text() if action == "help" else await menu_text(bot, message)
    keyboard = help_keyboard() if action == "help" else menu_keyboard()
    html = markdown_to_telegram_html(text)
    if message.caption is None or len(text) <= CAPTION_LIMIT:
        try:
            if message.caption is not None:
                await message.edit_caption(caption=html, reply_markup=keyboard)
            else:
                await message.edit_text(html, reply_markup=keyboard)
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return
            logger.warning("Cannot edit Telegram menu, posting a new panel")
        else:
            return
    await bot.bot_instance.send_message(
        chat_id=message.chat.id,
        text=html,
        reply_markup=keyboard,
        message_thread_id=get_thread_id(message),
    )


async def handle_menu_callback(
    bot: TelegramBot, message: Message, data: str, *, actor: User | None = None
) -> bool:
    """Consume the entire namespace. Never interpret forged or stale clicks as prompts."""
    markup = message.reply_markup
    displayed = (
        {
            button.callback_data
            for row in markup.inline_keyboard
            for button in row
            if button.callback_data
            and button.callback_data.startswith(MENU_PREFIX)
            and button.callback_data != button.text
        }
        if isinstance(markup, InlineKeyboardMarkup)
        else set()
    )
    if not displayed and not data.startswith(MENU_PREFIX):
        return False
    if (
        data not in displayed
        or not message.from_user
        or message.from_user.id != bot.bot_instance.id
    ):
        return True

    action = data.removeprefix(MENU_PREFIX)
    if action == "close":
        try:
            await message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            logger.debug("Telegram menu already closed or no longer editable")
    elif action in {"home", "help"}:
        await _edit_page(bot, message, action)
    elif action == "showfiles":
        await bot._on_showfiles(message, actor=actor)
    elif action in _MENU_COMMANDS:
        await _run_command(bot, message, action)
    return True


async def _run_command(bot: TelegramBot, message: Message, action: str) -> None:
    """Open selectors in their own message so the menu remains available."""
    from ductor_bot.messenger.telegram.callbacks import button_grid_to_markup

    key = get_session_key(message)
    command = f"/{action}"
    # Dispatch only registered commands. handle_message would fall back to a
    # provider prompt for an unregistered command.
    result = await bot._orch._command_registry.dispatch(command, bot._orch, key, command)
    if result is None:
        logger.error("Unregistered Telegram menu command: %s", command)
        return
    await send_rich(
        bot.bot_instance,
        key.chat_id,
        result.text,
        SendRichOpts(
            thread_id=get_thread_id(message),
            reply_to_message_id=message.message_id,
            reply_markup=button_grid_to_markup(result.buttons),
        ),
    )
