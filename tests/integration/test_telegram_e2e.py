"""Loopback Telegram Bot API, real aiogram dispatcher and provider parsers."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
from typing import Any
from unittest.mock import AsyncMock

import pytest
from aiogram.client.telegram import TelegramAPIServer
from aiogram.utils.backoff import Backoff
from aiohttp import web

from ductor_bot.cli.auth import AuthResult, AuthStatus
from ductor_bot.config import AgentConfig
from ductor_bot.messenger.telegram.app import TelegramBot
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.workspace.paths import DuctorPaths
from tests.cli.process_fakes import fake_process, fake_streaming_process

_TOKEN = "123456:local-test"
_BOT = {"id": 123456, "is_bot": True, "first_name": "Ductor", "username": "ductor_test_bot"}
_USER = {"id": 42, "is_bot": False, "first_name": "Alex"}
_GROUP = -10012345
_TIMESTAMP = 1770000000
_AUTH = {"claude": AuthResult("claude", AuthStatus.AUTHENTICATED)}


def _message(number: int, text: str, *, user=42, chat=42, topic=None) -> dict[str, Any]:
    message = {
        "message_id": number,
        "date": _TIMESTAMP,
        "chat": {"id": chat, "type": "supergroup" if chat < 0 else "private"},
        "from": {**_USER, "id": user},
        "text": text,
    }
    if topic is not None:
        message.update(is_topic_message=True, message_thread_id=topic)
    return {"update_id": number, "message": message}


class TelegramAPI:
    """A strict subset of the Bot API. Only the polling test supplies updates over HTTP."""

    def __init__(self, bot: TelegramBot) -> None:
        self.bot = bot
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.messages: list[dict[str, Any]] = []
        self.updates: asyncio.Queue[dict | None] = asyncio.Queue()
        self.commands: list[dict] = []
        self.unexpected: list[str] = []
        self.reject_caption = False
        self.rate_limit_edit = False
        self.acknowledged = asyncio.Event()
        self.last_update_id: int | None = None

    def requests(self, method: str) -> list[dict[str, str]]:
        return [payload for name, payload in self.calls if name == method]

    async def dispatch(self, update: dict) -> None:
        async with asyncio.timeout(5):
            await self.bot.dispatcher.feed_raw_update(self.bot.bot_instance, update)

    async def handle(self, request: web.Request) -> web.Response:
        method = request.match_info["method"]
        form = await request.post()
        fields = {k: v for k, v in form.items() if isinstance(v, str)}
        self.calls.append((method, fields))
        result: object
        if method == "getUpdates":
            return await self._poll(request, fields)
        if method == "getMe":
            result = {
                **_BOT,
                "can_join_groups": True,
                "can_read_all_group_messages": False,
                "supports_guest_queries": False,
                "supports_inline_queries": False,
                "needs_inline_query_location": False,
                "can_connect_to_business": False,
                "has_main_web_app": False,
                "has_topics_enabled": False,
                "allows_users_to_create_topics": False,
                "has_topic_sidebar": False,
                "can_manage_bots": False,
                "supports_join_request_queries": False,
            }
        elif method == "getFile":
            return web.json_response(
                {"ok": False, "error_code": 400, "description": "Bad Request: file is too big"},
                status=400,
            )
        elif method == "getMyCommands":
            result = self.commands if "scope" not in fields else []
        elif method == "setMyCommands":
            self.commands = json.loads(fields["commands"])
            result = True
        elif method in {
            "deleteWebhook",
            "sendChatAction",
            "setMessageReaction",
            "answerCallbackQuery",
            "deleteMessage",
        }:
            result = True
        elif method in {
            "sendMessage",
            "sendPhoto",
            "editMessageText",
            "editMessageReplyMarkup",
            "editMessageCaption",
        }:
            if method == "editMessageText" and self.rate_limit_edit:
                self.rate_limit_edit = False
                return web.json_response(
                    {
                        "ok": False,
                        "error_code": 429,
                        "description": "Too Many Requests",
                        "parameters": {"retry_after": 1},
                    },
                    status=429,
                )
            if method == "sendPhoto":
                return self._upload_photo(form, fields)
            result = self._record_message(fields)
        else:
            self.unexpected.append(method)
            raise web.HTTPNotImplemented
        return web.json_response({"ok": True, "result": result})

    def _upload_photo(self, form, fields: dict[str, str]) -> web.Response:
        upload = form[fields["photo"].removeprefix("attach://")]
        assert isinstance(upload, web.FileField)
        assert upload.file.read(8) == b"\x89PNG\r\n\x1a\n"
        if self.reject_caption and "caption" in fields:
            return web.json_response(
                {"ok": False, "error_code": 400, "description": "Bad Request: caption"},
                status=400,
            )
        return web.json_response({"ok": True, "result": self._record_message(fields)})

    async def _poll(self, request: web.Request, fields: dict[str, str]) -> web.Response:
        if fields.get("offset") == "-1":
            return web.json_response({"ok": True, "result": []})
        if self.last_update_id is not None and fields.get("offset") == str(self.last_update_id + 1):
            self.acknowledged.set()
        update = await self.updates.get()
        if update is None:
            assert request.transport is not None
            request.transport.abort()
            return web.Response()
        return web.json_response({"ok": True, "result": [update]})

    def _record_message(self, fields: dict[str, str]) -> dict[str, Any]:
        chat = int(fields["chat_id"])
        if "message_id" in fields:
            # Edits target the original message and keep its topic and content.
            msg = next(
                m
                for m in self.messages
                if m["message_id"] == int(fields["message_id"]) and m["chat"]["id"] == chat
            )
            msg.pop("reply_markup", None)
        else:
            msg = {
                "message_id": 1000 + len(self.messages),
                "date": _TIMESTAMP,
                "chat": {"id": chat, "type": "supergroup" if chat < 0 else "private"},
                "from": _BOT,
            }
            self.messages.append(msg)
        for key in ("text", "caption"):
            if key in fields:
                msg[key] = fields[key]
        if "reply_markup" in fields:
            msg["reply_markup"] = json.loads(fields["reply_markup"])
        if "message_thread_id" in fields:
            msg.update(is_topic_message=True, message_thread_id=int(fields["message_thread_id"]))
        return msg


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    for module in ("cli.auth", "orchestrator.commands", "orchestrator.selectors.model_selector"):
        monkeypatch.setattr(f"ductor_bot.{module}.check_all_auth", lambda *_args: _AUTH)
    monkeypatch.setattr("ductor_bot.cli.claude_provider.which", lambda _: "fake-claude")

    async def spawn(binary, *args, **_kwargs):
        assert binary == "fake-claude"
        result = json.dumps(
            {"type": "result", "session_id": "session-local", "result": "PONG"}
        ).encode()
        if "stream-json" in args:
            return fake_streaming_process(
                [
                    b'{"type":"assistant","message":{"content":[{"type":"text","text":"PONG"}]}}\n',
                    result + b"\n",
                ]
            )
        return fake_process(stdout=result)

    cli = AsyncMock(side_effect=spawn)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", cli)
    return cli


@pytest.fixture
async def api(tmp_path, monkeypatch, aiohttp_server, request):
    connect = socket.socket.connect

    def loopback_only(sock, address):
        if sock.family in {socket.AF_INET, socket.AF_INET6} and address[0] not in {
            "127.0.0.1",
            "::1",
        }:
            pytest.fail("Unexpected external network connection")
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    paths = DuctorPaths(ductor_home=tmp_path / "home")
    paths.workspace.mkdir(parents=True)
    for name in ("HOME", "USERPROFILE", "DUCTOR_HOME"):
        monkeypatch.setenv(name, str(paths.ductor_home))
    options = getattr(request, "param", {})
    if callable(options):
        options = options(tmp_path.resolve())
    if options.get("managed_topics"):
        monkeypatch.setattr("ductor_bot.topic_worker.distinct_uid", lambda _user: 2001)
    config = AgentConfig(
        telegram_token=_TOKEN,
        allowed_user_ids=[42],
        allowed_group_ids=[_GROUP],
        ductor_home=str(paths.ductor_home),
        update_check=False,
        **options,
    )
    bot = TelegramBot(config)
    orch = Orchestrator(config, paths)
    orch._providers.apply_auth_results(
        _AUTH,
        auth_status_enum=AuthStatus,
        cli_service=orch.cli_service,
    )
    bot._orchestrator = orch
    local = TelegramAPI(bot)
    app = web.Application(client_max_size=10 * 1024 * 1024)
    app.router.add_post(f"/bot{_TOKEN}/{{method}}", local.handle)
    server = await aiohttp_server(app)
    bot.bot_instance.session.api = TelegramAPIServer.from_base(str(server.make_url("/")))
    try:
        yield local
    finally:
        await bot.shutdown()
        assert not local.unexpected


async def test_poll_reconnects_keeps_offset_and_delivers_once(api, provider, monkeypatch):
    # Fail five polls after one good update. Keep real networking and retries,
    # skip only the accumulated backoff wait.
    monkeypatch.setattr(Backoff, "asleep", AsyncMock())
    api.rate_limit_edit = True
    api.updates.put_nowait(_message(101, "denied", user=7, chat=7))
    for _ in range(5):
        api.updates.put_nowait(None)
    api.last_update_id = 102
    api.updates.put_nowait(_message(102, "ping"))
    delivered = asyncio.Event()

    @api.bot.dispatcher.update.outer_middleware()
    async def finished(handler, event, data):
        result = await handler(event, data)
        if event.update_id == 102:
            delivered.set()
        return result

    polling = asyncio.create_task(api.bot.run())
    try:
        async with asyncio.timeout(8):
            await delivered.wait()
            await api.acknowledged.wait()
    finally:
        if not polling.done():
            await api.bot.dispatcher.stop_polling()
        assert await polling == 0
    assert [r.get("offset") for r in api.requests("getUpdates")] == [
        "-1",
        None,
        *(["102"] * 6),
        "103",
    ]
    assert api.commands
    assert len(api.requests("sendMessage")) == 1
    edits = api.requests("editMessageText")
    assert len(edits) == 2
    assert edits[0] == edits[1]
    assert [m["text"] for m in api.messages] == ["PONG"]
    provider.assert_awaited_once()


@pytest.mark.parametrize("reject_caption", [False, True])
async def test_start_upload_and_caption_fallback(api, provider, reject_caption):
    api.reject_caption = reject_caption
    await api.dispatch(_message(1, "/start"))
    photos = api.requests("sendPhoto")
    assert len(photos) == 1 + int(reject_caption)
    assert ("caption" in photos[-1]) is not reject_caption
    assert len(api.requests("sendMessage")) == int(reject_caption)
    keyboard = api.messages[-1]["reply_markup"]["inline_keyboard"]
    assert keyboard
    assert all(
        b.get("url") or 0 < len(b["callback_data"].encode()) <= 64 for row in keyboard for b in row
    )
    provider.assert_not_awaited()


async def test_auth_buttons_and_topic_isolation(api, provider):
    await api.dispatch(_message(1, "/start", user=7, chat=7))
    await api.dispatch(_message(2, "ignored", chat=-123))
    await api.dispatch(_message(3, "ignored", user=7, chat=_GROUP))
    assert not api.calls
    await api.dispatch(_message(4, "/effort", chat=_GROUP, topic=11))
    selector = api.messages[-1]
    assert selector["message_thread_id"] == 11
    rows = selector["reply_markup"]["inline_keyboard"]
    button = next(b for row in rows for b in row if b["text"] == "High")
    callback = {
        "id": "test",
        "chat_instance": "local",
        "message": selector,
        "data": button["callback_data"],
    }
    await api.dispatch({"update_id": 5, "callback_query": {**callback, "from": {**_USER, "id": 7}}})
    assert not api.requests("answerCallbackQuery")
    await api.dispatch({"update_id": 6, "callback_query": {**callback, "from": _USER}})
    assert api.requests("answerCallbackQuery")[0]["callback_query_id"] == "test"
    assert int(api.requests("editMessageText")[0]["message_id"]) == selector["message_id"]
    provider.assert_not_awaited()

    api.bot.config.streaming.enabled = False
    for number, topic in ((7, 11), (7, 11), (8, 12), (9, 11)):
        await api.dispatch(_message(number, "ping", chat=_GROUP, topic=topic))
    replies = [m for m in api.messages if m.get("text") == "PONG"]
    assert [m["message_thread_id"] for m in replies] == [11, 12, 11]
    assert provider.await_count == 3
    first, second, resumed = (call.args for call in provider.await_args_list)
    assert first[first.index("--effort") + 1] == "high"
    assert second[second.index("--effort") + 1] == "medium"
    assert "--resume" not in second
    assert resumed[resumed.index("--resume") + 1] == "session-local"


async def test_cli_timeout_preserves_session_for_next_message(api, provider):
    api.bot.config.streaming.enabled = False
    await api.dispatch(_message(1, "ping"))
    spawn = provider.side_effect
    stalled = fake_process()
    stalled.communicate.side_effect = TimeoutError
    provider.side_effect = [stalled]
    await api.dispatch(_message(2, "slow request"))
    assert "Timeout" in api.messages[-1]["text"]
    provider.side_effect = spawn
    await api.dispatch(_message(3, "continue"))
    resumed = provider.await_args.args
    assert resumed[resumed.index("--resume") + 1] == "session-local"
    assert api.messages[-1]["text"] == "PONG"


async def test_stop_interrupts_active_cli_without_waiting_for_chat_lock(api, provider, monkeypatch):
    api.bot.config.streaming.enabled = False
    running = asyncio.Event()
    stopped = asyncio.Event()
    process = fake_process()
    process.returncode = None

    async def blocked(**_kwargs):
        running.set()
        await stopped.wait()
        return b'{"result":"late result"}', b""

    def terminate(pid):
        assert pid == process.pid
        process.returncode = -15
        stopped.set()

    process.communicate.side_effect = blocked
    provider.side_effect = [process]
    monkeypatch.setattr("ductor_bot.cli.process_registry.terminate_process_tree", terminate)
    monkeypatch.setattr("ductor_bot.cli.process_registry._SIGTERM_GRACE_SECONDS", 0)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(api.dispatch(_message(1, "ping")))
        await running.wait()
        await api.dispatch(_message(2, "/stop"))
    assert stopped.is_set()
    assert not api.bot.sequential.is_busy(42)
    assert len(api.messages) == 1
    assert "late result" not in api.messages[0]["text"]
    provider.assert_awaited_once()


def _click(number: int, message: dict, data: str, *, user: int = 42) -> dict:
    return {
        "update_id": number,
        "callback_query": {
            "id": str(number),
            "chat_instance": "local",
            "message": message,
            "data": data,
            "from": {**_USER, "id": user},
        },
    }


@pytest.mark.parametrize(
    ("command", "edit"), [("/start", "editMessageCaption"), ("/menu", "editMessageText")]
)
async def test_menu_navigation_on_photo_and_text(api, provider, command, edit):
    await api.dispatch(_message(1, command, chat=_GROUP, topic=11))
    menu = api.messages[-1]
    assert menu["message_thread_id"] == 11
    await api.dispatch(_click(2, menu, "menu:help"))
    assert "/stop" in api.requests(edit)[0].get("caption", api.requests(edit)[0].get("text"))
    assert len(api.messages) == 1
    await api.dispatch(_click(3, menu, "menu:home"))
    assert len(api.requests(edit)) == 2
    await api.dispatch(_click(4, menu, "menu:close"))
    assert "reply_markup" not in menu
    await api.dispatch(_click(5, menu, "menu:status"))
    assert len(api.messages) == 1
    provider.assert_not_awaited()


async def test_menu_rejects_forged_callbacks_and_never_prompts_the_cli(api, provider):
    async with api.bot.sequential.get_lock(42):
        await api.dispatch(_message(1, "/menu"))
    menu = api.messages[-1]
    for number, action in enumerate(
        ("menu:restart", "menu:new", "upg:yes:123", "w:2", "free text"), 2
    ):
        await api.dispatch(_click(number, menu, action))
    assert len(api.messages) == 1
    assert len(api.requests("answerCallbackQuery")) == 5
    assert not api.requests("editMessageText")
    provider.assert_not_awaited()


async def test_menu_shortcuts_stay_in_the_topic_and_use_registered_commands(api, provider):
    await api.dispatch(_message(1, "/menu", chat=_GROUP, topic=11))
    menu = api.messages[-1]
    rows = menu["reply_markup"]["inline_keyboard"]
    actions = [b["callback_data"] for row in rows for b in row if "callback_data" in b]
    for number, data in enumerate(actions, 2):
        if data in {"menu:help", "menu:close"}:
            continue
        count = len(api.messages)
        await api.dispatch(_click(number, menu, data))
        assert len(api.messages) == count + 1, data
        assert api.messages[-1]["message_thread_id"] == 11
    provider.assert_not_awaited()


async def test_group_maintenance_commands_and_forged_buttons_are_ignored(
    api, provider, monkeypatch
):
    upgrade = AsyncMock()
    monkeypatch.setattr(api.bot, "_handle_upgrade_callback", upgrade)
    for number, command in enumerate(("/restart", "/UPGRADE", " /upgrade"), 1):
        await api.dispatch(_message(number, command, chat=_GROUP))
    assert not api.messages
    data = "upg:yes:0.21.0"
    button = {"text": "Upgrade", "callback_data": data}
    panel = _message(4, "upgrade available")["message"]
    panel.update({"from": _BOT, "reply_markup": {"inline_keyboard": [[button]]}})
    group = {"id": _GROUP, "type": "supergroup"}
    await api.dispatch(_click(5, {**panel, "chat": group}, data))
    await api.dispatch(_click(6, {**panel, "from": _USER}, data))
    await api.dispatch(_click(7, panel, "upg:yes:0.22.0"))
    await api.dispatch(_click(8, panel, "/upgrade"))
    upgrade.assert_not_called()
    await api.dispatch(_click(9, panel, data))
    upgrade.assert_awaited_once_with(42, 4, data, thread_id=None)
    provider.assert_not_awaited()


def _button(message: dict, label: str) -> str:
    return next(
        b["callback_data"]
        for row in message["reply_markup"]["inline_keyboard"]
        for b in row
        if b["text"].endswith(label)
    )


@pytest.mark.skipif(sys.platform != "linux", reason="descriptor-based file management")
async def test_files_confirms_one_operation_in_the_same_private_topic(api, provider, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    config = api.bot.config
    config.telegram_operator_ids = [42]
    config.file_management_enabled = True
    config.project_roots = {"42:7": str(project)}
    await api.dispatch(_message(3100, "/files", topic=7))
    card = api.messages[-1]
    assert card["text"] == str(project)
    assert card["message_thread_id"] == 7
    await api.dispatch(_click(3101, card, _button(card, "Manage")))
    await api.dispatch(_click(3102, card, _button(card, "New folder")))
    reply = _message(3103, "notes", topic=7)
    reply["message"]["reply_to_message"] = card
    await api.dispatch(reply)
    assert not (project / "notes").exists()
    confirm = _button(card, "Confirm")
    assert len(confirm.encode()) < 64
    assert "notes" not in confirm
    await api.dispatch(_click(3104, {**card, "message_id": 8888}, confirm))
    await api.dispatch(_click(3105, {**card, "message_thread_id": 8}, confirm))
    assert not (project / "notes").exists()
    await api.dispatch(_click(3106, card, confirm))
    assert (project / "notes").is_dir()
    edits = len(api.requests("editMessageText"))
    await api.dispatch(_click(3107, card, confirm))
    assert len(api.requests("editMessageText")) == edits
    provider.assert_not_awaited()


@pytest.mark.skipif(sys.platform != "linux", reason="descriptor-based file management")
async def test_files_stale_confirmation_never_removes_replacement(api, provider, tmp_path):
    project = tmp_path / "root"
    project.mkdir()
    file = project / "old.txt"
    file.write_text("before")
    config = api.bot.config
    config.telegram_operator_ids = [42]
    config.file_management_enabled = True
    config.project_roots = {"7": str(project)}
    await api.dispatch(_message(3200, "/showfiles", topic=7))
    card = api.messages[-1]
    for number, label in enumerate(("Files", "old.txt", "Manage", "Move to trash"), 3201):
        await api.dispatch(_click(number, card, _button(card, label)))
    assert str(file) in card["text"]
    file.write_text("replacement")
    await api.dispatch(_click(3205, card, _button(card, "Confirm")))
    assert file.read_text() == "replacement"
    assert "Unavailable" in card["text"]
    provider.assert_not_awaited()


async def test_files_defaults_to_read_only_with_no_agent_request(api, provider):
    await api.dispatch(_message(3300, "/files"))
    card = api.messages[-1]
    actions = [b["callback_data"] for row in card["reply_markup"]["inline_keyboard"] for b in row]
    assert all(value.startswith("sf:") for value in actions)
    await api.dispatch(_click(3301, card, "sf!../../secret"))
    await api.dispatch(_click(3302, card, "fm:forged"))
    provider.assert_not_awaited()


@pytest.mark.skipif(sys.platform != "linux", reason="descriptor-based file management")
async def test_files_upload_checks_size_after_download_and_needs_confirmation(
    api, provider, tmp_path, monkeypatch
):
    project = tmp_path / "project"
    project.mkdir()
    config = api.bot.config
    config.telegram_operator_ids = [42]
    config.file_management_enabled = True
    config.project_roots = {"42:7": str(project)}
    await api.dispatch(_message(3400, "/files", topic=7))
    card = api.messages[-1]

    def download(_file_id, *, destination, timeout):
        assert timeout == 30
        destination.write(b"content")

    send = AsyncMock(side_effect=download)
    monkeypatch.setattr(api.bot.bot_instance, "download", send)
    for offset, size in enumerate([4, 7]):
        if offset:
            await api.dispatch(_message(3410, "/files", topic=7))
            card = api.messages[-1]
        number = 3401 + offset * 10
        await api.dispatch(_click(number, card, _button(card, "Upload here")))
        reply = _message(number + 1, "", topic=7)
        reply["message"]["reply_to_message"] = {
            k: v for k, v in card.items() if k != "reply_markup"
        }
        reply["message"]["document"] = {
            "file_name": "report.txt",
            "file_size": size,
            "file_id": "f",
            "file_unique_id": "u",
        }
        await api.dispatch(reply)
        assert not (project / "report.txt").exists()
        assert send.await_count == offset
        await api.dispatch(_click(number + 2, card, _button(card, "Confirm")))
        assert send.await_count == offset + 1
        if not offset:
            assert not (project / "report.txt").exists()
    assert (project / "report.txt").read_bytes() == b"content"
    provider.assert_not_awaited()


@pytest.mark.skipif(sys.platform != "linux", reason="descriptor-based file management")
async def test_files_expired_actions_and_group_controls_are_inert(api, provider, tmp_path):
    project = tmp_path / "folder"
    project.mkdir()
    config = api.bot.config
    config.telegram_operator_ids = [42]
    config.file_management_enabled = True
    config.project_roots = {"7": str(project)}
    await api.dispatch(_message(3500, "/files", topic=7))
    card = api.messages[-1]
    manage = _button(card, "Manage")
    browser = api.bot._managed_browser
    browser._screens[(42, card["message_id"])].expires = 0
    await api.dispatch(_click(3501, card, manage))
    assert not api.requests("editMessageText")
    await api.dispatch(_message(3502, "/files", topic=7, chat=_GROUP))
    assert str(project) not in api.messages[-1]["text"]
    provider.assert_not_awaited()


@pytest.mark.parametrize("api", [{"group_quiet": "reply_only"}], indirect=True)
async def test_quiet_group_observes_without_posting_until_replied_to(api, provider):
    api.bot._bot_id = _BOT["id"]
    api.bot.config.scene.status_reaction = True
    await api.dispatch(_message(1, "remember this", chat=_GROUP, topic=11))
    reply = _message(2, "reply to another user", chat=_GROUP, topic=11)
    reply["message"]["reply_to_message"] = _message(1, "hello", chat=_GROUP, topic=11)["message"]
    await api.dispatch(reply)
    assert provider.await_count == 2
    assert not api.calls

    answer = _message(3, "what did you remember?", chat=_GROUP, topic=11)
    answer["message"]["reply_to_message"] = {**reply["message"]["reply_to_message"], "from": _BOT}
    await api.dispatch(answer)
    assert provider.await_count == 3
    assert [name for name, _ in api.calls] == ["sendMessage"]
    assert api.messages[0]["message_thread_id"] == 11
    assert "PONG" in api.messages[0]["text"]


@pytest.mark.parametrize("api", [{"group_quiet": "no_indicators"}], indirect=True)
async def test_quiet_group_only_swallows_exact_ack_before_footer(api, provider):
    api.bot.config.scene.seen_reaction = True
    api.bot.config.scene.technical_footer = True
    results = ["  <<SILENT_ACK>>\n", "<<SILENT_ACK>> with extra text", "<<SILENT_ACK>>"]
    provider.side_effect = [
        fake_process(stdout=json.dumps({"type": "result", "result": value}).encode())
        for value in results
    ]
    await api.dispatch(_message(1, "read", chat=_GROUP))
    assert not api.calls
    await api.dispatch(_message(2, "answer", chat=_GROUP))
    assert [name for name, _ in api.calls] == ["sendMessage"]
    assert "extra text" in api.messages[0]["text"]

    api.bot.config.streaming.enabled = False
    await api.dispatch(_message(3, "DM"))
    assert api.messages[-1]["chat"]["id"] == 42
    assert "SILENT_ACK" in api.messages[-1]["text"]
    assert api.requests("setMessageReaction")


@pytest.mark.parametrize(
    ("api", "visible"),
    [
        ({}, True),
        ({"group_media_error_notify": False}, False),
        ({"group_quiet": "reply_only"}, False),
    ],
    indirect=["api"],
)
async def test_group_media_failures_are_configurable_but_still_visible_in_dms(
    api, provider, visible
):
    for number, chat in enumerate((_GROUP, 42), 1):
        update = _message(number, "", chat=chat)
        update["message"]["document"] = {
            "file_id": "large",
            "file_unique_id": "local",
            "file_name": "video.mp4",
        }
        await api.dispatch(update)
    assert len(api.requests("getFile")) == 2
    chats = [m["chat"]["id"] for m in api.messages]
    assert chats == ([_GROUP, 42] if visible else [42])
    assert "download" in api.messages[-1]["text"]
    provider.assert_not_awaited()


@pytest.mark.parametrize("api", [{"telegram_operator_ids": [42]}], indirect=True)
async def test_skills_copy_and_preview_are_private_plain_text_without_execution(api, provider):
    api.bot.config.skills.sync_enabled = False
    root = api.bot._orch.paths.skills_dir
    for i in range(7):
        path = root / f"demo-{i}"
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(
            f'---\nname: demo-{i}\ndescription: "<file:secret> **plain**"\n---\nPrivate body.'
        )
    await api.dispatch(_message(1, "/skills", chat=_GROUP))
    assert not api.messages
    await api.dispatch(_message(2, "/menu"))
    await api.dispatch(_click(3, api.messages[-1], "menu:skills"))
    panel = api.messages[-1]
    await api.dispatch(_click(4, panel, "menu:skills:0:0"))
    assert "<file:secret> **plain**" in panel["text"]
    assert "Private body" not in panel["text"]
    request = api.requests("editMessageText")[-1]
    assert "parse_mode" not in request
    assert json.loads(request["link_preview_options"])["is_disabled"]
    button = panel["reply_markup"]["inline_keyboard"][0][0]
    assert button["copy_text"] == {"text": "/demo-0 "}
    assert "callback_data" not in button
    await api.dispatch(_click(5, panel, "/demo-0"))
    await api.dispatch(_click(6, panel, "menu:skills:0:1"))
    assert "/demo-6" in panel["text"]
    await api.dispatch(_message(7, "/skills demo-4"))
    assert "/demo-4" in api.messages[-1]["text"]
    await api.dispatch(_message(8, "/skills ../../private"))
    assert "not found" in api.messages[-1]["text"]
    provider.assert_not_awaited()


@pytest.mark.parametrize("api", [{"telegram_operator_ids": [42]}], indirect=True)
async def test_account_menu_visible_only_in_private_operator_chat(api, provider):
    api.bot.config.claude_accounts = {"a": "test-a", "b": "test-b"}
    api.bot.config.claude_account = "a"
    await api.dispatch(_message(1, "/help", chat=_GROUP))
    assert "/account" not in api.messages[-1]["text"]
    assert "/skills" not in api.messages[-1]["text"]
    await api.dispatch(_message(2, "/help"))
    assert "/account" in api.messages[-1]["text"]
    assert "/skills" in api.messages[-1]["text"]
    await api.dispatch(_message(3, "/menu"))
    await api.dispatch(_click(4, api.messages[-1], "menu:account"))
    assert api.messages[-1]["reply_markup"]["inline_keyboard"][0][0]["text"] == "b"
    assert api.bot.config.claude_account == "a"
    provider.assert_not_awaited()


async def test_skill_catalog_requires_explicit_operator_even_for_private_user(api, provider):
    await api.dispatch(_message(1, "/skills"))
    assert not api.calls
    await api.dispatch(_message(2, "/menu"))
    panel = api.messages[-1]
    await api.dispatch(_click(3, panel, "menu:skills"))
    assert "menu:skills" not in str(panel)
    assert len(api.messages) == 1
    provider.assert_not_awaited()


@pytest.mark.skipif(sys.platform != "linux", reason="descriptor-based file management")
@pytest.mark.parametrize("operation", ["pull", "push"])
async def test_files_git_preview_requires_current_grant_and_one_use_confirmation(
    api, provider, tmp_path, monkeypatch, operation
):
    from ductor_bot.files import managed_git as git

    root = tmp_path / "project"
    root.mkdir()
    project = git.GitProject(root=root, url="https://example.test/owner/project.git", branch="main")
    config = api.bot.config
    config.telegram_operator_ids = [42]
    config.file_management_enabled = True
    config.file_git_projects = [project]
    config.project_roots = {"42:7": str(root)}
    plan = git.SyncPlan(project, operation, "a" * 40, "b" * 40, ("hello",), (1, 2))
    prepare = AsyncMock(return_value=plan)
    execute = AsyncMock()
    monkeypatch.setattr(git, "prepare_sync", prepare)
    monkeypatch.setattr(git, "execute_sync", execute)
    for offset in range(2):
        config.file_git_projects = [project]
        number = 3600 + offset * 10
        await api.dispatch(_message(number, "/files", topic=7))
        card = api.messages[-1]
        await api.dispatch(_click(number + 1, card, _button(card, "Manage")))
        await api.dispatch(_click(number + 2, card, _button(card, "Git " + operation.title())))
        assert project.url in card["text"]
        assert project.branch in card["text"]
        assert "hello" in card["text"]
        assert plan.local in card["text"]
        assert plan.remote in card["text"]
        prepare.assert_awaited_with(project, operation)
        execute.assert_not_awaited()
        confirm = _button(card, "Confirm")
        if not offset:
            config.file_git_projects = []
        await api.dispatch(_click(number + 3, card, confirm))
        await api.dispatch(_click(number + 4, card, confirm))
    execute.assert_awaited_once_with(plan)
    provider.assert_not_awaited()


@pytest.mark.parametrize(
    "api",
    [{"provider": "omp", "model": "omp-lab", "omp_models": {"omp-lab": "lab/model"}}],
    indirect=True,
)
async def test_omp_routing_isolated_by_topic_and_verified_at_cli_exit(api, provider, monkeypatch):
    monkeypatch.setattr("ductor_bot.cli.omp_provider.which", lambda _: "fake-omp")
    auth = {"omp": AuthResult("omp", AuthStatus.INSTALLED)}
    orch = api.bot._orch
    orch._providers.apply_auth_results(
        auth, auth_status_enum=AuthStatus, cli_service=orch.cli_service
    )
    sessions = []

    def spawn(binary, *args, **_kwargs):
        assert binary == "fake-omp"
        flag = "--resume" if "--resume" in args else "--session-id"
        session = args[args.index(flag) + 1]
        sessions.append(session)
        header = {"type": "session", "id": session}
        answer = {
            "role": "assistant",
            "stopReason": "stop",
            "content": [{"type": "text", "text": "verified answer"}],
        }
        final = {"type": "agent_end", "isTerminal": True, "messages": [answer]}
        return fake_process(stdout=("\n".join(map(json.dumps, (header, final)))).encode())

    provider.side_effect = spawn
    for i, thread in enumerate((11, 11, 12), 1):
        await api.dispatch(_message(i, "ask OMP", chat=_GROUP, topic=thread))
        assert "verified answer" in api.messages[-1]["text"]
        assert api.messages[-1]["message_thread_id"] == thread
    assert sessions[0] == sessions[1] != sessions[2]


def _profiles(root):
    profiles = {"personal": root / "personal", "work": root / "work"}
    for path in profiles.values():
        path.mkdir(mode=0o700)
    return {
        "telegram_operator_ids": [42],
        "claude_accounts": {key: str(path) for key, path in profiles.items()},
        "claude_account": "personal",
    }


@pytest.mark.skipif(os.name != "posix", reason="Claude profiles require private POSIX directories")
@pytest.mark.parametrize("api", [_profiles], indirect=True)
async def test_account_switch_checks_identity_and_login_before_changing_cli(
    api, provider, monkeypatch
):
    config = api.bot.config
    paths = api.bot._orch.paths
    paths.config_dir.mkdir(exist_ok=True)
    paths.config_path.write_text('{"claude_account":"personal"}')
    work = config.claude_accounts["work"]
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "unrelated")
    await api.dispatch(_message(1, "/account", chat=_GROUP))
    await api.dispatch(_message(2, "/account", user=7, chat=7))
    assert not api.messages
    await api.dispatch(_message(3, "/account"))
    card = api.messages[-1]
    action = _button(card, "work")
    await api.dispatch(_click(4, card, action, user=7))
    await api.dispatch(_click(5, {**card, "message_id": 99}, action))
    assert config.claude_account == "personal"
    assert not api.requests("editMessageText")

    missing = {"claude": AuthResult("claude", AuthStatus.INSTALLED)}
    monkeypatch.setattr("ductor_bot.cli.auth.check_all_auth", lambda _directory: missing)
    await api.dispatch(_click(6, card, action))
    assert config.claude_account == "personal"
    assert json.loads(paths.config_path.read_text())["claude_account"] == "personal"
    monkeypatch.setattr("ductor_bot.cli.auth.check_all_auth", lambda _directory: _AUTH)
    await api.dispatch(_click(7, card, action))
    assert config.claude_account == "personal"
    await api.dispatch(_message(8, "/account"))
    current = api.messages[-1]
    await api.dispatch(_click(9, current, _button(current, "work")))
    assert config.claude_account == "work"
    assert json.loads(paths.config_path.read_text())["claude_account"] == "work"
    assert work not in str(api.messages)
    provider.assert_not_awaited()

    await api.dispatch(_message(10, "new request"))
    provider.assert_awaited_once()
    env = provider.await_args.kwargs["env"]
    assert env["CLAUDE_CONFIG_DIR"] == work
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert "PONG" in api.messages[-1]["text"]


def _conversation_setup(root):
    project = root / "project"
    project.mkdir()
    return {
        "telegram_operator_ids": [42],
        "project_picker_enabled": True,
        "project_roots": {"Demo": str(project)},
        "persona_prompt": True,
        "personas": {"reviewer": "Review the code.", "writer": "Explain the code."},
    }


@pytest.mark.parametrize("api", [_conversation_setup], indirect=True)
async def test_topic_holds_request_until_both_operator_choices_then_executes_once(api, provider):
    config = api.bot.config
    await api.dispatch(_message(1, "User content", chat=_GROUP, topic=11))
    project = api.messages[-1]
    assert project["message_thread_id"] == 11
    choice = _button(project, "Demo")
    assert config.project_roots["Demo"] not in str(project)
    await api.dispatch(_click(2, project, choice, user=7))
    await api.dispatch(_click(3, {**project, "message_thread_id": 12}, choice))
    await api.dispatch(_click(4, project, "project:unlisted"))
    assert not api.requests("editMessageText")
    await api.dispatch(_click(5, project, choice))
    persona = api.messages[-1]
    assert persona["message_thread_id"] == 11
    role = _button(persona, "reviewer")
    await api.dispatch(_click(6, persona, "persona:User content"))
    await api.dispatch(_click(7, persona, role, user=7))
    provider.assert_not_awaited()
    await api.dispatch(_click(8, persona, role))
    await api.dispatch(_click(9, persona, role))
    await api.dispatch(_click(10, project, choice))
    provider.assert_awaited_once()
    call = provider.await_args
    assert str(call.kwargs["cwd"]) == config.project_roots["Demo"]
    args = call.args
    assert args[args.index("--agent") + 1] == "reviewer"
    agents = json.loads(args[args.index("--agents") + 1])
    assert agents["reviewer"]["prompt"] == config.personas["reviewer"]
    assert "PONG" in api.messages[-1]["text"]
    assert api.messages[-1]["message_thread_id"] == 11

    await api.dispatch(_message(11, "/persona", chat=_GROUP, topic=11))
    selector = api.messages[-1]
    await api.dispatch(_click(12, selector, _button(selector, "writer")))
    await api.dispatch(_message(13, "other topic", chat=_GROUP, topic=12))
    assert _button(api.messages[-1], "Demo").startswith("project:")
    provider.assert_awaited_once()
    await api.dispatch(_message(14, "next request", chat=_GROUP, topic=11))
    assert provider.await_count == 2
    args = provider.await_args.args
    assert args[args.index("--agent") + 1] == "writer"


@pytest.mark.parametrize(
    "api",
    [
        {
            "telegram_operator_ids": [42],
            "group_mention_only": False,
            "managed_topics": [
                {
                    "chat_id": _GROUP,
                    "topic_id": 11,
                    "system_user": "dt-demo",
                    "allowed_user_ids": [7],
                }
            ],
        }
    ],
    indirect=True,
)
async def test_managed_topic_forbids_host_commands_callbacks_and_worker_fallback(
    api, provider, monkeypatch
):
    raw = "<file:/private/data> **plain**"
    worker = AsyncMock(side_effect=[raw, PermissionError("private diagnostic")])
    monkeypatch.setattr("ductor_bot.messenger.telegram.managed_topics.ask_worker", worker)
    for number, text in enumerate(("/account", "/persona", "/repo", "/files", "/upgrade"), 1):
        await api.dispatch(_message(number, text, chat=_GROUP, topic=11, user=7))
    await api.dispatch(_message(6, "wrong topic", chat=_GROUP, topic=12, user=7))
    await api.dispatch(_message(7, "General", chat=_GROUP, user=7))
    await api.dispatch(_message(8, "host user", chat=_GROUP, topic=11))
    await api.dispatch(_message(9, "guest in private chat", chat=7, user=7))
    anonymous = _message(10, "anonymous", chat=_GROUP, topic=11, user=7)
    anonymous["message"]["sender_chat"] = anonymous["message"]["chat"]
    await api.dispatch(anonymous)
    worker.assert_not_awaited()
    assert not api.calls

    question = _message(11, "guest request", chat=_GROUP, topic=11, user=7)
    await api.dispatch(question)
    await api.dispatch(question)
    worker.assert_awaited_once_with("dt-demo", "guest request")
    assert len(api.messages) == 1
    reply = api.messages[-1]
    assert reply["text"] == raw
    assert reply["message_thread_id"] == 11
    assert reply["chat"]["id"] == _GROUP
    assert "parse_mode" not in api.requests("sendMessage")[0]
    await api.dispatch(_click(12, reply, "menu:account", user=7))
    await api.dispatch(_click(13, reply, "menu:files"))
    assert len(api.requests("answerCallbackQuery")) == 2
    assert len(api.messages) == 1
    await api.dispatch(_message(14, "retry", chat=_GROUP, topic=11, user=7))
    assert worker.await_count == 2
    assert len(api.messages) == 2
    assert "unavailable" in api.messages[-1]["text"]
    assert "private diagnostic" not in str(api.calls)
    provider.assert_not_awaited()
