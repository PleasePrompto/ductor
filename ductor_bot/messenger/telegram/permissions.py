"""Access checks shared by host-management commands and callbacks."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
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
