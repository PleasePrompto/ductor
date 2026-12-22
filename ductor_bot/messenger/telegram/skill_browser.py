"""Private skill catalog. Telegram copies commands, it never submits them."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from typing import TYPE_CHECKING

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
)

from ductor_bot.i18n import t
from ductor_bot.messenger.telegram.permissions import can_maintain
from ductor_bot.workspace.skill_catalog import Skill, load_catalog

if TYPE_CHECKING:
    from aiogram.types import Message, User

    from ductor_bot.messenger.telegram.app import TelegramBot

_GROUP_SIZE = 8
_PAGE_SIZE = 6
_ROOT = "menu:skills:g:0"


def _nav(text: str, target: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=target)


def _copy(skill: Skill) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=skill.command, copy_text=CopyTextButton(text=f"{skill.command} ")
    )


def _description(skill: Skill, *, short: bool) -> str:
    text = skill.description
    if short and len(text) > 120:
        text = text[:119].rstrip() + "…"
    label = f" · {t('skills.manual')}" if skill.manual else ""
    return f"{skill.command}{label}\n{text}"


def _render(
    skills: list[Skill], section: str, page: int, name: str
) -> tuple[str, InlineKeyboardMarkup]:
    counts = Counter(skill.group for skill in skills)
    groups = sorted(counts)
    nav = []
    lines = []
    buttons = []
    if name:
        command = "/" + name.removeprefix("/")
        selected = next((skill for skill in skills if skill.command == command), None)
        if selected:
            lines = [_description(selected, short=False), t("skills.copy")]
            buttons = [_copy(selected)]
        else:
            lines = [t("skills.unknown")]
        nav.append(_nav(t("menu.skills"), _ROOT))
    elif section == "g":
        lines = [t("skills.available", count=len(skills)), t("skills.local")]
        size = _GROUP_SIZE
        start = page * size
        buttons = [
            _nav(f"{group} ({counts[group]})", f"menu:skills:{idx}:0")
            for idx, group in enumerate(groups[start : start + size], start)
        ]
        nav = _paging(section, page, len(groups), size)
    elif int(section) < len(groups):
        index = int(section)
        group = groups[index]
        entries = [skill for skill in skills if skill.group == group]
        start = page * _PAGE_SIZE
        shown = entries[start : start + _PAGE_SIZE]
        lines = [
            f"{group} · {t('skills.copy')}",
            *(_description(skill, short=True) for skill in shown),
        ]
        buttons = [_copy(skill) for skill in shown]
        nav = _paging(section, page, len(entries), _PAGE_SIZE)
        nav.insert(0, _nav(t("menu.skills"), f"menu:skills:g:{index // _GROUP_SIZE}"))
    if not buttons and not name:
        lines = [t("skills.empty")]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    if nav:
        rows.append(nav)
    rows.append([_nav(t("menu.home"), "menu:home"), _nav(t("menu.close"), "menu:close")])
    return "\n\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def _paging(section: str, page: int, count: int, size: int) -> list[InlineKeyboardButton]:
    buttons = []
    if page:
        buttons.append(_nav("←", f"menu:skills:{section}:{page - 1}"))
    if (page + 1) * size < count:
        buttons.append(_nav("→", f"menu:skills:{section}:{page + 1}"))
    return buttons


async def show_skills(
    bot: TelegramBot,
    message: Message,
    actor: User | None,
    *,
    action: str = "skills",
    name: str = "",
) -> None:
    if not bot.config.telegram_operator_ids or not can_maintain(
        bot.config, bot._agent_name, message, actor
    ):
        return
    match = re.fullmatch(r"skills:(g|[0-9]{1,3}):([0-9]{1,3})", action)
    if action != "skills" and match is None:
        return
    section, page = match.groups() if match else ("g", "0")
    skills = await asyncio.to_thread(load_catalog, bot._orch.paths, bot.config)
    text, markup = _render(skills, section, int(page), name)
    # Metadata is untrusted text. Bypass markdown, file tags and link previews.
    preview = LinkPreviewOptions(is_disabled=True)
    if match:
        try:
            await message.edit_text(
                text, reply_markup=markup, parse_mode=None, link_preview_options=preview
            )
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                raise
    else:
        await message.answer(
            text, reply_markup=markup, parse_mode=None, link_preview_options=preview
        )
