"""Host management requires an explicit identity and an unambiguous transport."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message
from pydantic import ValidationError

from ductor_bot.config import AgentConfig
from ductor_bot.messenger.telegram.middleware import AuthMiddleware
from ductor_bot.messenger.telegram.permissions import is_maintenance_command, is_private_operator


@pytest.mark.parametrize(
    "extra",
    [
        {"telegram_operator_ids": []},
        {"telegram_operator_ids": [-1]},
        {"telegram_operator_ids": [True]},
        {"allowed_user_ids": [1, 2]},
        {"transports": ["telegram", "matrix"]},
        {"api": {"enabled": True}},
        {"webhooks": {"enabled": True}},
    ],
)
def test_operator_mode_fails_closed(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(
            {
                "allowed_user_ids": [1],
                "telegram_operator_ids": [1],
                "file_management_enabled": True,
                **extra,
            }
        )


def test_cli_install_is_maintenance_command() -> None:
    assert is_maintenance_command("/cli install codex")
    assert is_maintenance_command("/cli@bot upgrade claude")
    assert is_maintenance_command("/cli")
    assert not is_maintenance_command("/model")


def test_operator_only_in_own_private_main_chat() -> None:
    config = AgentConfig(allowed_user_ids=[1], telegram_operator_ids=[1])
    for name, user, chat, kind, expected in (
        ("main", 1, 1, "private", True),
        ("main", 2, 2, "private", False),
        ("main", 1, 2, "private", False),
        ("main", 1, -2, "supergroup", False),
        ("agent", 1, 1, "private", False),
    ):
        assert (
            is_private_operator(config, agent_name=name, user_id=user, chat_id=chat, chat_type=kind)
            is expected
        )


async def test_auth_rejects_anonymous_and_bot_senders_and_stale_allowlist() -> None:
    auth = AuthMiddleware({1, 2}, allowed_group_ids={-1}, operator_ids=frozenset({1}))
    handler = AsyncMock()
    for uid, bot, anonymous in ((1, False, True), (1, True, False), (2, False, False)):
        chat = {"type": "supergroup", "id": -1}
        message = Message.model_validate(
            {
                "message_id": 1,
                "date": 1,
                "chat": chat,
                "from": {"id": uid, "is_bot": bot, "first_name": "Test"},
                "sender_chat": chat if anonymous else None,
            }
        )
        await auth(handler, message, {})
    handler.assert_not_called()


async def test_operator_cannot_be_substituted_in_private_chat_or_channel() -> None:
    auth = AuthMiddleware({1}, operator_ids=frozenset({1}))
    handler = AsyncMock()
    for chat_id, kind in ((2, "private"), (-100, "channel")):
        message = Message.model_validate(
            {
                "message_id": 1,
                "date": 1,
                "chat": {"id": chat_id, "type": kind},
                "from": {"id": 1, "is_bot": False, "first_name": "Test"},
            }
        )
        await auth(handler, message, {})
    handler.assert_not_called()
