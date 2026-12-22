"""Data models for multi-agent configuration."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, field_validator

from ductor_bot._home_defaults.workspace.tools.agent_tools._agent_paths import (
    check_agent_home,
    is_agent_name,
)
from ductor_bot.config import (
    AgentConfig,
    ApiConfig,
    CleanupConfig,
    CLIParametersConfig,
    DockerConfig,
    HeartbeatConfig,
    MatrixConfig,
    StreamingConfig,
    WebhookConfig,
)


class SubAgentConfig(BaseModel, hide_input_in_errors=True):
    """Minimal sub-agent definition from agents.json.

    Only ``name`` is strictly required. Telegram agents need ``telegram_token``
    and ``allowed_user_ids``; Matrix agents need ``matrix`` config.
    All other fields are optional and inherit from the main agent config.
    """

    name: str
    transport: str = "telegram"  # "telegram" | "matrix"

    # Telegram credentials (required when transport=telegram)
    telegram_token: str = ""
    allowed_user_ids: list[int] | None = None
    allowed_group_ids: list[int] | None = None

    # Matrix credentials (required when transport=matrix)
    matrix: MatrixConfig | None = None

    # Group behaviour
    group_mention_only: bool | None = None

    # Host projects require an explicit choice for each agent.
    cli_cwd: str | None = None

    # Optional overrides — inherit from main agent if None
    provider: str | None = None
    model: str | None = None
    log_level: str | None = None
    idle_timeout_minutes: int | None = None
    session_age_warning_hours: int | None = None
    daily_reset_hour: int | None = None
    daily_reset_enabled: bool | None = None
    max_budget_usd: float | None = None
    max_turns: int | None = None
    max_session_messages: int | None = None
    permission_mode: str | None = None
    cli_timeout: float | None = None
    reasoning_effort: str | None = None
    file_access: str | None = None
    streaming: StreamingConfig | None = None
    docker: DockerConfig | None = None
    heartbeat: HeartbeatConfig | None = None
    cleanup: CleanupConfig | None = None
    webhooks: WebhookConfig | None = None
    api: ApiConfig | None = None
    cli_parameters: CLIParametersConfig | None = None
    user_timezone: str | None = None

    @field_validator("name")
    @classmethod
    def _validate_agent_name(cls, name: str) -> str:
        if not is_agent_name(name):
            raise ValueError("Agent names must be a single portable directory name")
        return name


def merge_sub_agent_config(
    main: AgentConfig,
    sub: SubAgentConfig,
    agent_home: Path,
) -> AgentConfig:
    """Create a full AgentConfig by merging main config with sub-agent overrides.

    Merge: main agent defaults → ``agents.json`` explicit overrides (non-None).

    ``switch_model()`` keeps ``agents.json`` up-to-date when the user changes
    model/provider/reasoning_effort in a sub-agent chat, so no extra config
    layer is needed.
    """
    check_agent_home(agent_home)

    # AgentConfig normalizes a nonempty transports list before selecting the
    # primary transport. Start with no inherited accounts or transport choices.
    base = main.model_dump(
        exclude={
            "transport",
            "transports",
            "telegram_token",
            "allowed_user_ids",
            "allowed_group_ids",
            "allowed_channel_ids",
            "matrix",
            "slack",
        }
    )

    # agents.json explicit overrides (non-None fields win)
    overrides = sub.model_dump(exclude_none=True, exclude={"name"})
    base.update(overrides)

    base["ductor_home"] = str(agent_home)
    base["cli_cwd"] = sub.cli_cwd
    base["file_management_enabled"] = False
    base["managed_topics"] = []
    base["file_git_projects"] = []
    base["project_picker_enabled"] = False
    base["claude_accounts"] = {}
    base["claude_account"] = ""
    base["personas"] = {}
    base["persona_prompt"] = False
    if main.telegram_operator_ids:
        sub_users = sub.allowed_user_ids or []
        reserved = {topic.chat_id for topic in main.managed_topics}
        if reserved.intersection(sub.allowed_group_ids or []):
            raise ValueError("Managed groups cannot be shared with a sub-agent")
        if (
            sub.transport != "telegram"
            or not sub_users
            or not set(sub_users).issubset(main.telegram_operator_ids)
        ):
            msg = "Sub-agent users must be operators when host management is enabled"
            raise ValueError(msg)
        base["telegram_operator_ids"] = sub_users

    # Sub-agents don't need the user-facing API server (they use InterAgentBus).
    # Disable it unless the sub-agent explicitly provides an api config.
    if sub.api is None:
        base.setdefault("api", {})["enabled"] = False

    return AgentConfig(**base)
