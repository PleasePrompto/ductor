"""Restart only if the installed Telegram bot imports in a clean interpreter."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

from ductor_bot.i18n import t
from ductor_bot.infra.restart import EXIT_RESTART
from ductor_bot.messenger.telegram import upgrade_handler as handler


@pytest.fixture
def upgrade(monkeypatch):
    bot = MagicMock()
    bot._upgrade_lock = asyncio.Lock()
    bot._exit_code = 0
    bot.bot_instance = AsyncMock()
    bot.dispatcher = AsyncMock()
    pipeline = AsyncMock(return_value=(True, "1.1.0", ""))
    sentinel = MagicMock()
    probe = MagicMock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(handler, "get_current_version", lambda: "1.0.0")
    monkeypatch.setattr(handler, "perform_upgrade_pipeline", pipeline)
    monkeypatch.setattr(handler, "write_upgrade_sentinel", sentinel)
    monkeypatch.setattr(subprocess, "run", probe)
    return bot, pipeline, probe, sentinel


@pytest.mark.parametrize(
    "failure",
    [
        subprocess.CompletedProcess([], 1, stderr=b"private diagnostics"),
        subprocess.TimeoutExpired("private diagnostics", 30),
        OSError("private diagnostics"),
    ],
)
async def test_failed_import_keeps_polling(upgrade, failure, caplog):
    bot, _, probe, sentinel = upgrade
    if isinstance(failure, Exception):
        probe.side_effect = failure
    else:
        probe.return_value = failure
    await handler.handle_upgrade_callback(bot, 42, 3, "upg:yes:1.1.0", thread_id=7)
    probe.assert_called_once()
    sentinel.assert_not_called()
    bot.dispatcher.stop_polling.assert_not_awaited()
    assert bot._exit_code == 0
    assert not bot._upgrade_lock.locked()
    bot.bot_instance.send_message.assert_awaited_with(
        42, t("upgrade_handler.import_failed"), parse_mode=None, message_thread_id=7
    )
    assert "private diagnostics" not in repr(bot.bot_instance.mock_calls) + caplog.text


async def test_successful_import_precedes_restart(upgrade):
    bot, _, probe, sentinel = upgrade
    calls = MagicMock()
    calls.attach_mock(probe, "probe")
    calls.attach_mock(sentinel, "sentinel")
    calls.attach_mock(bot.dispatcher.stop_polling, "stop")
    await handler.handle_upgrade_callback(bot, 42, 3, "upg:yes:1.1.0")
    assert [call[0] for call in calls.mock_calls] == ["probe", "sentinel", "stop"]
    assert probe.call_args.args[0] == [
        sys.executable,
        "-I",
        "-c",
        "from ductor_bot.messenger.telegram.app import TelegramBot",
    ]
    assert 0 < probe.call_args.kwargs["timeout"] <= 60
    assert bot._exit_code == EXIT_RESTART


async def test_unchanged_version_skips_import_and_restart(upgrade):
    bot, pipeline, probe, sentinel = upgrade
    pipeline.return_value = (False, "1.0.0", "")
    await handler.handle_upgrade_callback(bot, 42, 3, "upg:yes:1.1.0")
    probe.assert_not_called()
    sentinel.assert_not_called()
    bot.dispatcher.stop_polling.assert_not_awaited()
