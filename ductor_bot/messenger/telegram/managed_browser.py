"""Private operator file browser. A button refers to one short-lived server-side action."""

from __future__ import annotations

import asyncio
import io
import logging
import secrets
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from ductor_bot.files import managed as fs
from ductor_bot.files import managed_git as git
from ductor_bot.i18n import t
from ductor_bot.messenger.telegram.permissions import is_private_operator
from ductor_bot.messenger.telegram.topic import get_thread_id
from ductor_bot.workspace.project_roots import resolve_project_root

if TYPE_CHECKING:
    from aiogram.types import Message, User
    from typing_extensions import Buffer

    from ductor_bot.messenger.telegram.app import TelegramBot

logger = logging.getLogger(__name__)

PREFIX = "fm:"
_EXPIRY = 120
_PAGE_SIZE = 8
_MAX_SCREENS = 32
_Operation = Literal[
    "download", "upload", "mkdir", "rename", "trash", "move", "copy", "pull", "push"
]


class _Upload(io.BytesIO):
    def write(self, data: Buffer) -> int:
        if self.tell() + memoryview(data).nbytes > fs.MAX_BYTES:
            raise fs.ManagedFileError
        return super().write(data)


@dataclass(frozen=True, slots=True)
class _View:
    root: Path | None = None
    item: fs.Node | None = None
    page: int = 0
    operation: _Operation | None = None
    step: Literal["browse", "files", "manage", "input", "preview", "execute"] = "browse"
    source: tuple[fs.Node, ...] = ()
    name: str = ""
    upload_id: str = ""
    size: int = 0
    project: git.GitProject | None = None
    plan: git.SyncPlan | None = None


@dataclass(slots=True)
class _Screen:
    topic: int | None
    home: _View
    expires: float = field(default_factory=lambda: time.monotonic() + _EXPIRY)
    actions: dict[str, _View] = field(default_factory=dict)
    rows: list[list[InlineKeyboardButton]] = field(default_factory=list)
    reply: _View | None = None

    def row(self, *choices: tuple[str, _View]) -> None:
        row = []
        for label, target in choices:
            key = PREFIX + secrets.token_urlsafe(16)
            self.actions[key] = target
            row.append(InlineKeyboardButton(text=label[:55], callback_data=key))
        self.rows.append(row)

    def pages(self, view: _View, count: int) -> None:
        if count <= _PAGE_SIZE:
            return
        choices = []
        if view.page:
            choices.append(("◀", replace(view, page=view.page - 1)))
        if (view.page + 1) * _PAGE_SIZE < count:
            choices.append(("▶", replace(view, page=view.page + 1)))
        if choices:
            self.row(*choices)

    def markup(self) -> InlineKeyboardMarkup | None:
        return InlineKeyboardMarkup(inline_keyboard=self.rows) if self.rows else None


def _label(key: str) -> str:
    return t(f"file_browser.{key}")


def _has_managed_buttons(message: Message) -> bool:
    return bool(
        message.reply_markup
        and any(
            (button.callback_data or "").startswith(PREFIX)
            for row in message.reply_markup.inline_keyboard
            for button in row
        )
    )


def _identity(message: Message) -> tuple[int, int]:
    return message.chat.id, message.message_id


def _list(screen: _Screen, view: _View, roots: tuple[Path, ...]) -> str:
    start = view.page * _PAGE_SIZE
    if not view.root or not view.item:
        for root in roots[start : start + _PAGE_SIZE]:
            screen.row(("📁 " + root.name, _View(root, fs.inspect(root, root))))
        screen.pages(view, len(roots))
        return _label("projects") if roots else _label("unavailable")
    item, root = view.item, view.root
    if item.folder:
        entries = fs.list_nodes(root, item)
        files = view.step == "files"
        visible = [child for child in entries if child.folder != files]
        for child in visible[start : start + _PAGE_SIZE]:
            screen.row(
                (
                    ("📁 " if child.folder else "📄 ") + child.path.name,
                    replace(view, item=child, step="browse", page=0),
                )
            )
        screen.pages(view, len(visible))
        if view.source:
            screen.row(
                (_label("paste"), replace(view, step="preview", name=view.source[0].path.name))
            )
        elif not files:
            screen.row(
                (_label("files"), replace(view, step="files", page=0)),
                (_label("upload"), replace(view, step="input", operation="upload")),
            )
    else:
        screen.row((_label("download"), replace(view, operation="download", step="preview")))
    if not view.source and view.step != "files":
        screen.row((_label("manage"), replace(view, step="manage")))
    _navigation(screen, view)
    title = str(item.path)
    if view.source:
        title = f"{_label(view.operation or 'move')} · {view.source[0].path}\n→ {title}"
    return title


def _navigation(screen: _Screen, view: _View) -> None:
    root, item = view.root, view.item
    if not root or not item:
        return
    if view.step == "files":
        screen.row((_label("btn_back"), replace(view, step="browse", page=0)))
        return
    if item.path != root:
        parent = fs.inspect(root, item.path.parent)
        screen.row((_label("btn_back"), replace(view, item=parent, page=0)))
    if view.source:
        screen.row((_label("cancel"), _View(root, fs.inspect(root, root))))
    else:
        screen.row((_label("home"), screen.home), (_label("projects"), _View()))


def _manage(screen: _Screen, view: _View, roots: tuple[Path, ...]) -> str:
    item = view.item
    if not item or not view.root:
        raise fs.ManagedFileError
    if item.folder:
        screen.row((_label("mkdir"), replace(view, operation="mkdir", step="input")))
    if view.project and item.path == view.root:
        screen.row(
            ("Git Pull", replace(view, operation="pull", step="preview")),
            ("Git Push", replace(view, operation="push", step="preview")),
        )
    if item.path != view.root:
        # Capture the exact source now, before a name or destination is entered.
        source = fs.manifest(view.root, item, roots)
        parent = fs.inspect(view.root, item.path.parent)
        change = _View(root=view.root, item=parent, source=source)
        screen.row(
            (_label("rename"), replace(change, operation="rename", step="input")),
            (_label("trash"), replace(change, operation="trash", step="preview")),
        )
        screen.row(
            (_label("move"), replace(change, operation="move")),
            (_label("copy"), replace(change, operation="copy")),
        )
    screen.row((_label("btn_back"), _View(view.root, item)))
    return str(item.path)


def _preview(screen: _Screen, view: _View) -> str:
    if not view.operation or not view.item:
        raise fs.ManagedFileError
    lines = [_label(view.operation)]
    if view.source:
        lines.extend(
            [str(view.source[0].path), f"{len(view.source)} · {sum(n.size for n in view.source)} B"]
        )
    if view.operation != "trash":
        lines.append("→ " + str(view.item.path / view.name))
    if view.size:
        lines.append(f"{view.size} B")
    screen.row((_label("confirm"), replace(view, step="execute")), (_label("cancel"), screen.home))
    return "\n".join(lines)


def _render(screen: _Screen, view: _View, roots: tuple[Path, ...]) -> str:
    if view.root and (
        view.root not in roots
        or not view.item
        or fs.inspect(view.root, view.item.path) != view.item
    ):
        raise fs.ManagedFileError
    if view.step == "manage":
        return _manage(screen, view, roots)
    if view.step == "input" and view.item:
        screen.reply = view
        screen.row((_label("cancel"), screen.home))
        instruction = "reply_upload" if view.operation == "upload" else "reply_name"
        return f"{_label(instruction)}\n{view.item.path}"
    if view.step == "preview":
        return _preview(screen, view)
    return _list(screen, view, roots)


class ManagedBrowser:
    """The operator ID equals the chat ID. Each card is also bound to a topic and message."""

    def __init__(self, bot: TelegramBot) -> None:
        self._bot = bot
        self._screens: dict[tuple[int, int], _Screen] = {}
        self._operations = asyncio.Lock()

    def _allowed(self, message: Message, actor: User | None) -> bool:
        config = self._bot._config
        return bool(
            config.file_management_enabled
            and actor
            and not actor.is_bot
            and message.sender_chat is None
            and is_private_operator(
                config,
                agent_name=self._bot._agent_name,
                user_id=actor.id,
                chat_id=message.chat.id,
                chat_type=message.chat.type,
            )
        )

    def _remember(self, key: tuple[int, int], screen: _Screen) -> None:
        if not screen.rows:
            return
        if len(self._screens) >= _MAX_SCREENS:
            del self._screens[next(iter(self._screens))]
        self._screens[key] = screen

    async def open(self, message: Message, actor: User | None) -> bool:
        if not self._allowed(message, actor):
            return False
        config = self._bot._config
        topic = get_thread_id(message)
        roots = await asyncio.to_thread(fs.project_roots, config, self._bot._orch.paths)
        target = resolve_project_root(
            config.project_roots,
            chat_id=message.chat.id,
            topic_id=topic,
            topic_name=self._bot._orch._sessions.resolve_topic_name(message.chat.id, topic),
        )
        home = _View()
        try:
            if target and Path(target) in roots:
                root = Path(target)
                home = _View(root, await asyncio.to_thread(fs.inspect, root, root))
            screen = _Screen(topic, home)
            text = await asyncio.to_thread(_render, screen, home, roots)
        except (fs.ManagedFileError, OSError):
            screen = _Screen(topic, home)
            text = _label("unavailable")
        sent = await self._bot.bot_instance.send_message(
            chat_id=message.chat.id,
            message_thread_id=topic,
            text=text,
            parse_mode=None,
            reply_markup=screen.markup(),
        )
        self._remember((message.chat.id, sent.message_id), screen)
        return True

    def _active(self, message: Message, actor: User | None) -> _Screen | None:
        if (
            not self._allowed(message, actor)
            or not message.from_user
            or message.from_user.id != self._bot.bot_instance.id
        ):
            return None
        screen = self._screens.get(_identity(message))
        if (
            not screen
            or screen.topic != get_thread_id(message)
            or time.monotonic() >= screen.expires
        ):
            return None
        return screen

    async def callback(self, message: Message, actor: User, data: str) -> None:
        previous = self._active(message, actor)
        if not previous or data not in previous.actions:
            return
        # Consume all buttons from this card before awaiting a network or filesystem call.
        del self._screens[_identity(message)]
        await self._replace(message, previous, previous.actions[data])

    async def reply(self, message: Message) -> bool:
        original = message.reply_to_message
        if not original:
            return False
        # Some Telegram clients omit the original keyboard when quoting a card.
        if _identity(original) not in self._screens and not _has_managed_buttons(original):
            return False
        previous = self._active(original, message.from_user)
        if (
            not previous
            or not previous.reply
            or get_thread_id(message) != previous.topic
            or not self._allowed(message, message.from_user)
            or original.chat.id != message.chat.id
        ):
            return True
        del self._screens[_identity(original)]
        view = previous.reply
        if view.operation == "upload":
            doc = message.document
            if (
                doc
                and doc.file_name
                and doc.file_size is not None
                and 0 <= doc.file_size <= fs.MAX_BYTES
            ):
                view = replace(
                    view,
                    step="preview",
                    upload_id=doc.file_id,
                    name=doc.file_name,
                    size=doc.file_size,
                )
            else:
                view = replace(view, step="preview", name="")
        else:
            view = replace(view, step="preview", name=message.text or "")
        await self._replace(original, previous, view)
        return True

    async def _replace(self, message: Message, old: _Screen, view: _View) -> None:
        screen = _Screen(old.topic, old.home)
        try:
            roots = await asyncio.to_thread(
                fs.project_roots, self._bot._config, self._bot._orch.paths
            )
            text = await self._advance(message, screen, view, roots)
        except git.GitError as exc:
            # GitError has fixed public messages and never contains Git output.
            screen.row((_label("projects"), _View()))
            text = f"Git · {exc}"
        except (fs.ManagedFileError, OSError, TelegramAPIError) as exc:
            logger.info(
                "File action unavailable operation=%s cause=%s", view.operation, type(exc).__name__
            )
            screen = _Screen(old.topic, _View())
            screen.row((_label("projects"), _View()))
            text = _label("unavailable")
        await self._bot.bot_instance.edit_message_text(
            chat_id=message.chat.id,
            message_id=message.message_id,
            text=text,
            parse_mode=None,
            reply_markup=screen.markup(),
        )
        self._remember(_identity(message), screen)

    async def _advance(
        self, message: Message, screen: _Screen, view: _View, roots: tuple[Path, ...]
    ) -> str:
        if view.step == "manage":
            project = next(
                (p for p in self._bot._config.file_git_projects if p.root == view.root), None
            )
            view = replace(view, project=project)
        if view.step in {"preview", "execute"} and view.operation in {"upload", "mkdir", "rename"}:
            fs.check_name(view.name)
        if view.step != "execute" and view.operation not in {"pull", "push"}:
            return await asyncio.to_thread(_render, screen, view, roots)
        if self._operations.locked():
            raise fs.ManagedFileError
        async with self._operations:
            if view.operation in {"pull", "push"}:
                return await self._sync(screen, view, roots)
            await self._execute(message, view, roots)
            screen.row((_label("projects"), _View()))
            return _label("complete")

    async def _sync(self, screen: _Screen, view: _View, roots: tuple[Path, ...]) -> str:
        project = view.project
        if (
            not project
            or project not in self._bot._config.file_git_projects
            or project.root not in roots
            or project.root != view.root
            or view.operation not in ("pull", "push")
            or await asyncio.to_thread(fs.inspect, project.root, project.root) != view.item
        ):
            raise fs.ManagedFileError
        if view.step == "preview":
            plan = await git.prepare_sync(project, view.operation)
            screen.row(
                (_label("confirm"), replace(view, step="execute", plan=plan)),
                (_label("cancel"), screen.home),
            )
            source, target = (
                (plan.remote, plan.local) if view.operation == "push" else (plan.local, plan.remote)
            )
            title = f"Git {plan.action.title()} · {project.branch} · {len(plan.commits)}"
            return "\n".join(
                (title, str(project.root), project.url, f"{source} → {target}", *plan.commits)
            )
        if not view.plan or view.plan.project != project or view.plan.action != view.operation:
            raise fs.ManagedFileError
        await git.execute_sync(view.plan)
        screen.row((_label("projects"), _View()))
        return _label("complete")

    async def _execute(self, message: Message, view: _View, roots: tuple[Path, ...]) -> None:
        root, item = view.root, view.item
        if not root or root not in roots or not item:
            raise fs.ManagedFileError
        if view.source and any(p.is_relative_to(view.source[0].path) for p in roots):
            raise fs.ManagedFileError
        if view.operation == "download":
            data = await asyncio.to_thread(fs.read_file, root, item)
            await self._bot.bot_instance.send_document(
                chat_id=message.chat.id,
                message_thread_id=get_thread_id(message),
                document=BufferedInputFile(data, filename=item.path.name),
            )
        elif view.operation == "mkdir":
            await asyncio.to_thread(fs.create, root, item, view.name)
        elif view.operation == "upload":
            with _Upload() as buffer:
                await self._bot.bot_instance.download(
                    view.upload_id, destination=buffer, timeout=30
                )
                current = await asyncio.to_thread(
                    fs.project_roots, self._bot._config, self._bot._orch.paths
                )
                if (
                    len(buffer.getbuffer()) != view.size
                    or root not in current
                    or message.chat.id not in self._bot._config.telegram_operator_ids
                    or message.chat.id not in self._bot._config.allowed_user_ids
                ):
                    raise fs.ManagedFileError
                await asyncio.to_thread(fs.create, root, item, view.name, buffer.getvalue())
        elif view.operation == "trash":
            await asyncio.to_thread(fs.trash, root, view.source)
        elif view.operation in {"rename", "move", "copy"}:
            await asyncio.to_thread(
                fs.transfer, root, view.source, item, view.name, copy=view.operation == "copy"
            )
        else:
            raise fs.ManagedFileError
