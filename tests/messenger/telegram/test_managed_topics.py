"""Managed Telegram groups never enter the host assistant or its delivery path."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.client.session.aiohttp import AiohttpSession
from pydantic import ValidationError

from ductor_bot import topic_worker
from ductor_bot.config import AgentConfig
from ductor_bot.messenger.telegram import managed_topics
from ductor_bot.messenger.telegram.app import TelegramBot
from ductor_bot.messenger.telegram.polling import ManagedReply

_TOPIC = {"chat_id": -123, "topic_id": 7, "system_user": "dt-blue", "allowed_user_ids": [99]}
_SETTINGS = {
    "telegram_token": "42:local-test",
    "allowed_user_ids": [1],
    "telegram_operator_ids": [1],
    "allowed_group_ids": [-123],
    "group_mention_only": False,
    "managed_topics": [_TOPIC],
}


@pytest.mark.parametrize(
    "change",
    [
        {"allowed_group_ids": []},
        {"telegram_operator_ids": []},
        {"managed_topics": [_TOPIC, _TOPIC]},
        {"managed_topics": [_TOPIC, {**_TOPIC, "topic_id": 8}]},
        {"managed_topics": [{**_TOPIC, "allowed_user_ids": [1]}]},
        {"managed_topics": [{**_TOPIC, "allowed_user_ids": []}]},
        {"managed_topics": [{**_TOPIC, "topic_id": 0}]},
        {"managed_topics": [{**_TOPIC, "typo": 7}]},
    ],
)
def test_invalid_topic_bindings(change: dict[str, object]) -> None:
    with (
        patch.object(topic_worker, "distinct_uid", return_value=2000),
        pytest.raises(ValidationError),
    ):
        AgentConfig.model_validate({**_SETTINGS, **change})


def _update(mid: int, **overrides: object) -> dict[str, object]:
    return {
        "update_id": mid,
        "message": {
            "message_id": mid,
            "date": 1,
            "from": {"id": 99, "first_name": "Guest", "is_bot": False},
            "chat": {"id": -123, "type": "supergroup"},
            "is_topic_message": True,
            "message_thread_id": 7,
            "text": "Question",
            **overrides,
        },
    }


@pytest.fixture
async def bot():
    with patch.object(topic_worker, "distinct_uid", return_value=2000):
        app = TelegramBot(AgentConfig.model_validate(_SETTINGS))
    try:
        yield app
    finally:
        await app.bot_instance.session.close()


async def test_real_dispatcher_reserves_group_and_rejects_host_delivery(bot: TelegramBot) -> None:
    worker = AsyncMock(return_value="<file:/etc/hosts>")
    private = {"chat": {"id": 99, "type": "private"}, "is_topic_message": False}
    owner = {"from": {"id": 1, "first_name": "Owner", "is_bot": False}}
    with (
        patch.object(managed_topics, "ask_worker", worker),
        patch.object(AiohttpSession, "make_request", new_callable=AsyncMock) as send,
    ):
        for index, overrides in enumerate(
            (
                {"text": "/upgrade"},
                {"text": "/showfiles"},
                {"text": None, "caption": "attachment"},
                {"message_thread_id": 8},
                {"is_topic_message": False},
                {"sender_chat": {"id": -123, "type": "supergroup"}},
                {"from": {"id": 99, "first_name": "Bot", "is_bot": True}},
                {"from": {"id": 88, "first_name": "Other", "is_bot": False}},
                private,
                owner,
                {**owner, "message_thread_id": 8, "text": "/status"},
            ),
            start=1,
        ):
            await bot.dispatcher.feed_raw_update(bot.bot_instance, _update(index, **overrides))
        worker.assert_not_awaited()
        send.assert_not_awaited()
        for _ in range(2):
            await bot.dispatcher.feed_raw_update(bot.bot_instance, _update(50))
        worker.assert_awaited_once_with("dt-blue", "Question")
        send.assert_awaited_once()
        reply = send.call_args.args[1]
        assert isinstance(reply, ManagedReply)
        assert reply.chat_id == -123
        assert reply.message_thread_id == 7
        assert reply.text == "<file:/etc/hosts>"
        assert reply.parse_mode is None
        assert reply.link_preview_options.is_disabled
        with pytest.raises(PermissionError, match="managed group"):
            await bot.bot_instance.send_message(-123, "host notification")
        send.assert_awaited_once()


async def test_worker_failure_never_retries_with_host_cli(bot: TelegramBot) -> None:
    with (
        patch.object(managed_topics, "ask_worker", side_effect=PermissionError("sensitive")),
        patch.object(AiohttpSession, "make_request", new_callable=AsyncMock) as send,
        patch("asyncio.create_subprocess_exec") as spawn,
    ):
        await bot.dispatcher.feed_raw_update(bot.bot_instance, _update(1))
        send.assert_awaited_once()
        reply = send.call_args.args[1]
        assert "sensitive" not in reply.text
        spawn.assert_not_called()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix socket credentials")
@pytest.mark.parametrize("authorized", [False, True])
async def test_linux_peer_verification_before_sending(tmp_path: Path, authorized: bool) -> None:
    path = tmp_path / "worker.sock"
    seen = asyncio.get_running_loop().create_future()

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        topic_worker._verify_peer(writer, os.geteuid())
        data = await reader.readline()
        seen.set_result(data)
        if data:
            await topic_worker._send(writer, "answer")
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_unix_server(accept, path=path)
    expected_uid = os.geteuid() if authorized else os.geteuid() + 1
    async with server, asyncio.timeout(3):
        with (
            patch.object(topic_worker, "_socket_path", return_value=path),
            patch.object(topic_worker, "distinct_uid", return_value=expected_uid),
        ):
            if authorized:
                assert await topic_worker.ask_worker("dt-blue", "question") == "answer"
                assert await seen == b'"question"\n'
            else:
                with pytest.raises(PermissionError, match="peer identity"):
                    await topic_worker.ask_worker("dt-blue", "question")
                assert await seen == b""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix socket credentials")
def test_worker_identity_cannot_be_root_or_host_user() -> None:
    for uid in (0, os.geteuid()):
        with (
            patch("pwd.getpwnam", return_value=MagicMock(pw_uid=uid)),
            pytest.raises(ValueError, match="distinct non-root"),
        ):
            topic_worker.distinct_uid("dt-blue")


async def test_worker_subprocess_minimal_and_stateless(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DUCTOR_HOME", "elsewhere")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unrelated")
    fake = MagicMock(returncode=0)
    fake.stdin.drain = AsyncMock()
    fake.stdout.read = AsyncMock(side_effect=[b"answer", b""])
    fake.wait = AsyncMock(return_value=0)
    with patch("asyncio.create_subprocess_exec", return_value=fake) as spawn:
        result = await topic_worker._reply(Path("/usr/bin/claude"), tmp_path, "--model injected")
    assert result == "answer"
    command = spawn.call_args.args
    assert "--model injected" not in command
    assert "--no-session-persistence" in command
    assert "--safe-mode" in command
    assert command[command.index("--tools") + 1] == ""
    fake.stdin.write.assert_called_once_with(b"--model injected")
    assert set(spawn.call_args.kwargs["env"]) == {"HOME", "PATH", "LANG"}
    assert spawn.call_args.kwargs["cwd"] == tmp_path


async def test_operator_mode_blocks_stale_notifications_before_network(bot: TelegramBot) -> None:
    with patch.object(AiohttpSession, "make_request", new_callable=AsyncMock) as send:
        for destination in (99, 2, -321, "@unlisted"):
            with pytest.raises(PermissionError, match="allowlist"):
                await bot.bot_instance.send_message(destination, "private notification")
        send.assert_not_awaited()
        await bot.bot_instance.send_message(1, "private notification")
        send.assert_awaited_once()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux service accounts")
@pytest.mark.parametrize(
    ("shell", "shared_group"), [("/bin/sh", False), ("/usr/sbin/nologin", True)]
)
def test_worker_must_have_private_group_and_no_login(shell: str, shared_group: bool) -> None:
    account = MagicMock(pw_uid=2402, pw_gid=2401 if shared_group else 2402, pw_shell=shell)
    with (
        patch("pwd.getpwnam", return_value=account),
        patch("os.getuid", return_value=2401),
        patch("os.geteuid", return_value=2401),
        patch("os.getegid", return_value=2401),
        pytest.raises(ValueError, match="non-login"),
    ):
        topic_worker.distinct_uid("dt-blue")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux service accounts")
def test_worker_rejects_writable_or_relative_launch_path(tmp_path: Path) -> None:
    executable = tmp_path / "claude"
    executable.write_text("test file")
    executable.chmod(0o770)
    with pytest.raises(PermissionError, match="root-controlled"):
        topic_worker._trusted_executable(executable)
    with pytest.raises(PermissionError, match="absolute"):
        topic_worker._trusted_executable(Path("claude"))
