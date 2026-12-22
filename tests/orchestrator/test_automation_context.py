"""Automation may supply one bounded report to its own destination only."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

from ductor_bot.bus.bus import MessageBus
from ductor_bot.cli.types import AgentResponse
from ductor_bot.cron.manager import CronJob, CronManager
from ductor_bot.cron.observer import CronObserver
from ductor_bot.messenger.telegram.transport import TelegramTransport
from ductor_bot.orchestrator.automation_context import AutomationContext
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.orchestrator.flows import _prepare_normal
from ductor_bot.session import SessionKey
from ductor_bot.webhook.models import WebhookResult

if TYPE_CHECKING:
    import pytest


async def test_cron_supplies_only_a_delivered_opted_in_result(orch: Orchestrator) -> None:
    manager = CronManager(jobs_path=orch.paths.cron_jobs_path)
    job = CronJob("brief", "Morning", "", "0 7 * * *", "brief", "write", chat_id=-1, topic_id=9)
    manager.add_job(job)
    observer = CronObserver(orch.paths, manager, config=orch.config, codex_cache=MagicMock())
    orch._observers.cron = observer
    bus = MessageBus()
    transport = AsyncMock(transport_name="tg")
    bus.register_transport(transport)
    orch.wire_observers_to_bus(bus)
    key = SessionKey.telegram(-1, 9)
    routing = (-1, 9, "tg")
    await observer._deliver_result(job.id, job.title, "disabled", "success", routing)
    assert orch._observers.automation_context.apply(key, "question") == "question"
    job.inject_into_session = True
    assert CronJob.from_dict(job.to_dict()).inject_into_session
    transport.deliver.side_effect = OSError("down")
    await observer._deliver_result(job.id, job.title, "failed", "success", routing)
    assert orch._observers.automation_context.apply(key, "question") == "question"
    transport.deliver.side_effect = None
    await observer._deliver_result(job.id, job.title, "error", "error", routing)
    assert orch._observers.automation_context.apply(key, "question") == "question"
    await observer._deliver_result(job.id, job.title, "briefing\ntoken=hidden", "success", routing)
    assert orch._observers.automation_context.apply(SessionKey.telegram(-1, 8), "other") == "other"
    assert orch._observers.automation_context.apply(SessionKey("mx", -1, 9), "other") == "other"
    req, _ = await _prepare_normal(orch, key, "expand")
    assert "briefing" in req.prompt
    assert "hidden" not in req.prompt
    assert "expand" in req.prompt
    assert "briefing" not in (req.append_system_prompt or "")
    next_req, _ = await _prepare_normal(orch, key, "more")
    assert "briefing" not in next_req.prompt


async def test_reset_discards_pending_report(orch: Orchestrator) -> None:
    key = SessionKey.telegram(101)
    orch._observers.automation_context.remember(key, "before reset")
    await orch.reset_active_provider_session(key)
    assert orch._observers.automation_context.apply(key, "new") == "new"


def test_report_expiry_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    cache = AutomationContext()
    key = SessionKey.telegram(8, 3)
    cache.remember(key, "old")
    cache.remember(key, "X" * 20_000)
    assert cache.apply(key, "read").count("X") == 8_000
    monkeypatch.setattr("ductor_bot.orchestrator.automation_context.time.monotonic", lambda: 10.0)
    cache.remember(key, "old")
    monkeypatch.setattr(
        "ductor_bot.orchestrator.automation_context.time.monotonic", lambda: 90_000.0
    )
    assert cache.apply(key, "new") == "new"


async def test_first_task_question_uses_resumable_topic_session(orch: Orchestrator) -> None:
    orch._cli_service.execute = AsyncMock(
        return_value=AgentResponse(result="answer", session_id="followup", is_error=False)
    )
    await orch.inject_prompt("question", 1, "task_question:id", topic_id=8, transport="telegram")
    req, _ = await _prepare_normal(orch, SessionKey.telegram(1, 8), "next")
    assert req.resume_session == "followup"
    assert await orch._sessions.get_active(SessionKey.telegram(1, 9)) is None


async def test_webhook_target_cannot_fallback_or_send_file_directives(orch: Orchestrator) -> None:
    key = SessionKey.telegram(-91, 7)
    result = WebhookResult("id", "news", "cron_task", "news <file:/secret>", "success", target=key)
    bus = MessageBus()
    other = AsyncMock(transport_name="mx")
    bus.register_transport(other)
    await orch._observers._deliver_webhook(bus, result)
    other.deliver_broadcast.assert_not_awaited()
    assert orch._observers.automation_context.apply(key, "new") == "new"

    bot = MagicMock()
    bot.bot_instance = AsyncMock()
    bus.register_transport(TelegramTransport(bot))
    await orch._observers._deliver_webhook(bus, result)
    bot.bot_instance.send_message.assert_awaited_once()
    kwargs = bot.bot_instance.send_message.await_args.kwargs
    assert kwargs["chat_id"] == -91
    assert kwargs["message_thread_id"] == 7
    bot.bot_instance.send_document.assert_not_awaited()
    assert "news" in orch._observers.automation_context.apply(key, "new")
