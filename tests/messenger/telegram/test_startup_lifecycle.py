"""Tests for startup lifecycle detection and auto-recovery in _on_startup."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from ductor_bot.infra.startup_state import StartupInfo, StartupKind
from ductor_bot.infra.updater import write_upgrade_sentinel
from ductor_bot.messenger.telegram import startup
from ductor_bot.text.response_format import (
    recovery_notification_text,
    startup_notification_text,
)


class TestStartupNotification:
    def test_first_start_produces_message(self) -> None:
        text = startup_notification_text(StartupKind.FIRST_START.value)
        assert text
        assert "First start" in text

    def test_reboot_produces_message(self) -> None:
        text = startup_notification_text(StartupKind.SYSTEM_REBOOT.value)
        assert text
        assert "reboot" in text.lower()

    def test_restart_is_silent(self) -> None:
        text = startup_notification_text(StartupKind.SERVICE_RESTART.value)
        assert text == ""


class TestRecoveryNotification:
    async def test_manual_repair_reports_running_version(self, tmp_path, monkeypatch) -> None:
        write_upgrade_sentinel(tmp_path, chat_id=42, old_version="0.20.1", new_version="0.30.0")
        monkeypatch.setattr(startup, "get_current_version", lambda: "0.30.1")
        bot = MagicMock()
        bot._orch.paths.ductor_home = tmp_path
        bot._orch.paths.startup_state_path = tmp_path / "startup.json"
        bot.notification_service.notify = AsyncMock()

        await startup._handle_recovery(bot, {"chat_id": 42})

        bot.notification_service.notify.assert_awaited_once()
        user, message = bot.notification_service.notify.await_args.args
        assert user == 42
        assert "0.20.1" in message
        assert "0.30.1" in message
        assert "0.30.0" not in message

    def test_foreground_recovery(self) -> None:
        text = recovery_notification_text("foreground", "fix the auth bug")
        assert "Interrupted" in text
        assert "fix the auth bug" in text

    def test_named_session_recovery(self) -> None:
        text = recovery_notification_text("named_session", "deploy", "redowl")
        assert "redowl" in text
        assert "deploy" in text


class TestStartupInfo:
    def test_round_trip(self) -> None:
        info = StartupInfo(
            kind=StartupKind.FIRST_START,
            boot_id="abc-123",
            started_at="2026-03-02T12:00:00+00:00",
        )
        assert info.kind == StartupKind.FIRST_START
        assert info.boot_id == "abc-123"
