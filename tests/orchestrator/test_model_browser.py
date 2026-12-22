"""Tests for the paginated, searchable provider model browser."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

from ductor_bot.cli.codex_cache import CodexModelCache
from ductor_bot.cli.codex_discovery import CodexModelInfo
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.orchestrator.selectors.model_selector import (
    handle_model_callback,
    show_provider_models,
)
from ductor_bot.session.key import SessionKey


def _models(count: int) -> list[CodexModelInfo]:
    return [
        CodexModelInfo(
            id=f"gpt-{index}",
            display_name=f"GPT {index}",
            description=f"Model number {index}",
            supported_efforts=("low", "medium", "high"),
            default_effort="medium",
            is_default=index == 0,
        )
        for index in range(count)
    ]


@contextmanager
def _with_codex_cache(orch: Orchestrator, models: list[CodexModelInfo]) -> Any:
    cache = CodexModelCache(
        last_updated=datetime.now(UTC).isoformat(),
        models=models,
    )
    observer = MagicMock()
    observer.get_cache = MagicMock(return_value=cache)
    old = getattr(orch._observers, "codex_cache_obs", None)
    orch._observers.codex_cache_obs = observer
    try:
        yield
    finally:
        orch._observers.codex_cache_obs = old


async def test_browser_paginates_large_catalog(orch: Orchestrator) -> None:
    key = SessionKey(chat_id=1)
    with _with_codex_cache(orch, _models(10)):
        resp = await handle_model_callback(orch, key, "ms:p:codex")

    assert resp.buttons is not None
    labels = [btn.text for row in resp.buttons.rows for btn in row]
    callbacks = [btn.callback_data for row in resp.buttons.rows for btn in row]
    assert "Page 1/2" in resp.text
    assert "Next »" in labels
    assert "ms:g:1" in callbacks
    assert "GPT 7" in labels
    assert "GPT 8" not in labels


async def test_browser_next_page_preserves_query(orch: Orchestrator) -> None:
    key = SessionKey(chat_id=1)
    with _with_codex_cache(orch, _models(10)):
        first = await show_provider_models(orch, key, "codex", query="model")
        second = await handle_model_callback(orch, key, "ms:g:1")

    assert "Page 1/2" in first.text
    assert "Page 2/2" in second.text
    assert "Filter:" in second.text
    assert second.buttons is not None
    labels = [btn.text for row in second.buttons.rows for btn in row]
    assert "GPT 8" in labels


async def test_browser_filters_by_keyword(orch: Orchestrator) -> None:
    with _with_codex_cache(orch, _models(3)):
        resp = await show_provider_models(orch, SessionKey(chat_id=1), "codex", query="gpt-1")

    assert resp.buttons is not None
    labels = [btn.text for row in resp.buttons.rows for btn in row]
    assert "GPT 1" in labels
    assert "GPT 2" not in labels
    assert "Filter: `gpt-1`" in resp.text
    assert "Clear filter" in labels
