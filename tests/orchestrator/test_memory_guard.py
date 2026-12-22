"""Owner alerts and byte caps are independent of provider compaction."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from ductor_bot.config import AgentConfig, MemoryGuardConfig
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.orchestrator.flows import _prepare_normal
from ductor_bot.session import SessionKey


async def test_byte_guard_applies_only_to_injected_copy(orch: Orchestrator) -> None:
    content = "ab🌍 after globe"
    orch.paths.mainmemory_path.write_text(content, encoding="utf-8")
    orch.config.memory_guard = MemoryGuardConfig(warn_bytes=1, max_inject_bytes=5)
    orch.config.allowed_user_ids = [42, 43]
    notify = AsyncMock()
    orch.memory_guard.notify = notify
    req, _ = await _prepare_normal(orch, SessionKey.telegram(-12, 9), "hello")
    assert req.append_system_prompt == "ab"
    assert orch.paths.mainmemory_path.read_text(encoding="utf-8") == content
    notify.assert_awaited_once()
    owner, warning = notify.await_args.args
    assert owner == 42
    assert str(len(content.encode())) in warning
    assert content not in warning


async def test_alert_deduplicated_across_topics_and_restart(
    orch: Orchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    orch.config.memory_guard = MemoryGuardConfig(warn_bytes=10)
    orch.config.allowed_user_ids = [42]
    notify = AsyncMock()
    orch.memory_guard.notify = notify
    memory = "x" * 11
    orch.paths.mainmemory_path.write_text(memory, encoding="utf-8")
    monkeypatch.setattr("ductor_bot.orchestrator.memory_guard.time.time", lambda: 100_000.0)
    await asyncio.gather(*(orch.memory_guard.read(orch.config) for _ in range(3)))
    other = Orchestrator(orch.config, orch.paths)
    other.memory_guard.notify = notify
    assert await other.memory_guard.read(orch.config) == memory
    notify.assert_awaited_once()
    monkeypatch.setattr("ductor_bot.orchestrator.memory_guard.time.time", lambda: 186_400.0)
    await other.memory_guard.read(orch.config)
    assert notify.await_count == 2


async def test_disabled_guard_and_unavailable_owner_do_not_interrupt_session(
    orch: Orchestrator,
) -> None:
    memory = "test entries"
    orch.paths.mainmemory_path.write_text(memory, encoding="utf-8")
    notify = AsyncMock(side_effect=OSError("network down"))
    orch.memory_guard.notify = notify
    orch.config.memory_guard = MemoryGuardConfig(warn_bytes=1)
    assert await orch.memory_guard.read(orch.config) == memory
    notify.assert_not_awaited()
    orch.config.allowed_user_ids = [42]
    orch.config.memory_guard = MemoryGuardConfig(warn_bytes=0)
    assert await orch.memory_guard.read(orch.config) == memory
    notify.assert_not_awaited()
    orch.config.memory_guard = MemoryGuardConfig(warn_bytes=1)
    assert await orch.memory_guard.read(orch.config) == memory
    notify.assert_awaited_once()


@pytest.mark.parametrize("field", ["warn_bytes", "max_inject_bytes"])
def test_negative_limits_rejected(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        AgentConfig.model_validate({"memory_guard": {field: -1}})


async def test_alert_prefers_explicit_telegram_operator(orch: Orchestrator) -> None:
    orch.config.allowed_user_ids = [12, 42]
    orch.config.telegram_operator_ids = [42]
    orch.config.memory_guard = MemoryGuardConfig(warn_bytes=1)
    orch.paths.mainmemory_path.write_text("test", encoding="utf-8")
    notify = AsyncMock()
    orch.memory_guard.notify = notify
    await orch.memory_guard.read(orch.config)
    notify.assert_awaited_once()
    assert notify.await_args.args[0] == 42
