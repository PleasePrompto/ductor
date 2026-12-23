"""Access checks shared by host-management commands and callbacks."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiogram.types import Message, User

    from ductor_bot.config import AgentConfig


def is_private_operator(
    config: AgentConfig,
    *,
    agent_name: str,
    user_id: int,
    chat_id: int,
    chat_type: str,
) -> bool:
    """A privileged action requires an explicit operator in their private main bot chat."""
    return (
        agent_name == "main"
        and chat_type == "private"
        and user_id == chat_id
        and user_id in config.telegram_operator_ids
        and user_id in config.allowed_user_ids
    )


def is_maintenance_command(text: str) -> bool:
    """Cover mentions and whitespace also when text bypasses the command filter."""
    words = text.split(maxsplit=1)
    return bool(words and words[0].partition("@")[0].lower() in {"/upgrade", "/restart", "/cli"})


def can_maintain(config: AgentConfig, agent_name: str, message: Message, user: User | None) -> bool:
    """Preserve private upgrade/restart for allowlisted users outside operator mode."""
    if user is None or user.is_bot or message.sender_chat is not None:
        return False
    if config.telegram_operator_ids:
        return is_private_operator(
            config,
            agent_name=agent_name,
            user_id=user.id,
            chat_id=message.chat.id,
            chat_type=message.chat.type,
        )
    return (
        agent_name == "main"
        and message.chat.type == "private"
        and message.chat.id == user.id
        and user.id in config.allowed_user_ids
    )
