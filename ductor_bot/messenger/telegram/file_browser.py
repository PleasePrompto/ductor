"""Interactive file browser for the ~/.ductor directory.

Renders the ductor home directory as a navigable inline-keyboard tree.
Folders are clickable buttons that edit the message in-place; files are
listed in the text body for reference.

Callback data encoding (must fit 64 bytes):
    ``sf:<rel_path>``  -- navigate to directory (empty = root)
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ductor_bot.files.browser import list_directory
from ductor_bot.i18n import t
from ductor_bot.security.paths import is_path_safe
from ductor_bot.text.response_format import SEP, fmt

if TYPE_CHECKING:
    from ductor_bot.workspace.paths import DuctorPaths

SF_PREFIX = "sf:"
SF_FILE_PREFIX = "sf!"

_MAX_BUTTONS_PER_ROW = 3


def is_file_browser_callback(data: str) -> bool:
    """Return True if *data* belongs to the file browser."""
    return data.startswith((SF_PREFIX, SF_FILE_PREFIX))


async def file_browser_start(paths: DuctorPaths) -> tuple[str, InlineKeyboardMarkup]:
    """Build the initial ``/showfiles`` response for the root directory."""
    return await asyncio.to_thread(_build_view, paths, "")


async def handle_file_browser_callback(
    paths: DuctorPaths,
    data: str,
) -> tuple[str, InlineKeyboardMarkup]:
    """Navigate the read-only browser. Retired agent-request buttons are inert."""
    rel = data[len(SF_PREFIX) :] if data.startswith(SF_PREFIX) else ""
    return await asyncio.to_thread(_build_view, paths, rel)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _build_view(paths: DuctorPaths, rel: str) -> tuple[str, InlineKeyboardMarkup]:
    """Build the text + keyboard for a directory listing."""
    base = paths.ductor_home.resolve()
    target = (base / rel).resolve() if rel else base

    if (
        any(part.startswith(".") for part in Path(rel).parts)
        or not is_path_safe(target, [base])
        or not target.is_dir()
    ):
        return fmt(
            t("file_browser.header"), SEP, t("file_browser.directory_not_found")
        ), InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=t("file_browser.btn_back"), callback_data="sf:")]
            ]
        )

    dirs, files = list_directory(target)

    display_path = f"~/.ductor/{rel}" if rel else "~/.ductor/"
    if not display_path.endswith("/"):
        display_path += "/"

    body_lines = [f"  {d}/" for d in dirs]
    body_lines.extend(f"  {f}" for f in files)

    if not body_lines:
        body_lines.append(f"  {t('file_browser.empty')}")

    text = fmt(t("file_browser.header"), SEP, f"`{display_path}`\n\n" + "\n".join(body_lines), SEP)

    # Build keyboard: folder buttons in rows of _MAX_BUTTONS_PER_ROW
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for d in dirs[:90]:
        child_rel = f"{rel}/{d}" if rel else d
        if len(f"sf:{child_rel}".encode()) <= 64:
            row.append(InlineKeyboardButton(text=f"{d}/", callback_data=f"sf:{child_rel}"))
        if len(row) >= _MAX_BUTTONS_PER_ROW:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    # Back button (not at root)
    if rel:
        parent = str(Path(rel).parent)
        parent_cb = "sf:" if parent == "." else f"sf:{parent}"
        rows.append(
            [InlineKeyboardButton(text=t("file_browser.btn_back"), callback_data=parent_cb)]
        )

    if not rows:
        rows.append([InlineKeyboardButton(text=t("file_browser.home"), callback_data=SF_PREFIX)])
    return text[:2000], InlineKeyboardMarkup(inline_keyboard=rows)
