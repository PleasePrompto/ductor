"""Private task status aggregates only metadata for long-running work."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from ductor_bot.config import AgentConfig, TasksConfig
from ductor_bot.messenger.telegram.task_progress import TaskProgress
from ductor_bot.tasks.models import TaskEntry


def _entry(chat_id: int, age: int, *, topic: int | None = None) -> TaskEntry:
    return TaskEntry(
        "id",
        chat_id,
        "main",
        "private name",
        "sensitive",
        "codex",
        "model",
        "running",
        created_at=time.time() - age,
        thread_id=topic,
    )


def test_progress_is_opt_in_and_enforces_rate_limits() -> None:
    assert not TasksConfig().progress_updates
    with pytest.raises(ValueError, match="progress_interval_seconds"):
        TasksConfig(progress_interval_seconds=1)


async def test_only_one_message_per_allowed_private_topic_without_output() -> None:
    bot = MagicMock()
    config = AgentConfig(
        allowed_user_ids=[42],
        telegram_operator_ids=[42],
        tasks=TasksConfig(progress_updates=True),
    )
    bot._config = config
    bot._agent_name = "main"
    bot.bot_instance = AsyncMock()
    bot.bot_instance.send_message.return_value.message_id = 9
    entries = [
        _entry(42, 65, topic=7),
        _entry(42, 40, topic=7),
        _entry(-1, 500),
        _entry(42, 1),
        _entry(43, 45),
        _entry(44, 55),
    ]
    registry = bot._orch.task_hub.registry
    registry.list_all.return_value = entries
    progress = TaskProgress(bot)
    await progress.refresh()
    registry.list_all.assert_called_once_with(parent_agent="main")
    bot.bot_instance.send_message.assert_awaited_once()
    kwargs = bot.bot_instance.send_message.await_args.kwargs
    assert kwargs["chat_id"] == 42
    assert kwargs["message_thread_id"] == 7
    assert "2" in kwargs["text"]
    assert "private" not in kwargs["text"]
    assert "sensitive" not in kwargs["text"]
    entries[0].created_at -= 30
    await progress.refresh()
    bot.bot_instance.edit_message_text.assert_awaited_once()
    entries[0].status = "done"
    entries[1].status = "waiting"
    await progress.refresh()
    bot.bot_instance.delete_message.assert_awaited_once_with(chat_id=42, message_id=9)
    bot.bot_instance.send_message.assert_awaited_once()


async def test_no_progress_for_ambiguous_transport() -> None:
    bot = MagicMock()
    bot._config = AgentConfig(
        allowed_user_ids=[42],
        transports=["telegram", "matrix"],
        tasks=TasksConfig(progress_updates=True),
    )
    bot.bot_instance = AsyncMock()
    bot._orch.task_hub.registry.list_all.return_value = [_entry(42, 99)]
    await TaskProgress(bot).refresh()
    bot.bot_instance.send_message.assert_not_awaited()
