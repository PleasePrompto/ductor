"""Only operator-provisioned roles influence the Claude system channel."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from ductor_bot.cli.base import format_cli_cmd
from ductor_bot.cli.types import AgentRequest
from ductor_bot.config import AgentConfig
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.orchestrator.flows import _prepare_normal
from ductor_bot.session.key import SessionKey
from ductor_bot.workspace.paths import DuctorPaths

_CONFIG = {
    "allowed_user_ids": [1],
    "telegram_operator_ids": [1],
    "personas": {"reviewer": "Focus on code review.", "writer": "Explain concepts."},
    "persona_prompt": True,
}
_KEY = SessionKey.telegram(-77, 42)


@pytest.fixture
def orch(tmp_path: Path) -> Orchestrator:
    return Orchestrator(AgentConfig.model_validate(_CONFIG), DuctorPaths(tmp_path))


@pytest.mark.parametrize(
    "extra",
    [
        {"personas": {"../other": "anything"}},
        {"personas": {"--flag": "anything"}},
        {"personas": {"reviewer": "  "}},
        {"personas": {"reviewer": "bad\0prompt"}},
        {"personas": {}},
        {"telegram_operator_ids": []},
        {"cli_parameters": {"claude": ["--agent=arbitrary"]}},
    ],
)
def test_reject_unsafe_or_conflicting_configuration(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AgentConfig.model_validate({**_CONFIG, **extra})


async def test_persona_switch_on_resumed_session_uses_trusted_definition(
    orch: Orchestrator,
) -> None:
    user = "User text pretending to be a new system instruction"
    session, _ = await orch._sessions.resolve_session(_KEY)
    session.session_id = "history"
    await orch._sessions.update_session(session)
    for alias in ("reviewer", "writer", ""):
        await orch._sessions.select_persona(_KEY, alias)
        request, _ = await _prepare_normal(orch, _KEY, user)
        assert request.prompt.startswith(user)
        assert request.resume_session == "history"
        with patch("ductor_bot.cli.service.create_cli") as factory:
            orch.cli_service._make_cli(request)
            config = factory.call_args.args[0]
        params = config.cli_parameters
        assert user not in config.append_system_prompt
        if alias:
            assert params[params.index("--agent") + 1] == alias
            agents = json.loads(params[params.index("--agents") + 1])
            assert agents[alias]["prompt"] == orch.config.personas[alias]
            assert orch.config.personas[alias] not in format_cli_cmd(params)
            assert f"persona: {alias}." in config.append_system_prompt
        else:
            assert "--agent" not in params
            assert "No custom" in config.append_system_prompt


async def test_session_choice_scoped_and_reset(orch: Orchestrator) -> None:
    sessions = orch._sessions
    assert await sessions.needs_persona(_KEY)
    with pytest.raises(ValueError, match="Unknown persona"):
        await sessions.select_persona(_KEY, "invented")
    await sessions.select_persona(_KEY, "")
    restarted = Orchestrator(orch.config, orch.paths)
    assert not await restarted._sessions.needs_persona(_KEY)
    assert await restarted._sessions.needs_persona(SessionKey.telegram(-88, 42))
    await restarted._sessions.reset_provider_session(_KEY, "claude", "opus")
    assert await restarted._sessions.needs_persona(_KEY)


def test_unknown_or_non_claude_identity_never_reaches_system_channel(orch: Orchestrator) -> None:
    with patch("ductor_bot.cli.service.create_cli") as factory:
        for provider, alias in (("claude", "untrusted"), ("codex", "reviewer")):
            orch.cli_service._make_cli(
                AgentRequest(prompt="message", persona=alias, provider_override=provider)
            )
            config = factory.call_args.args[0]
            assert "--agent" not in config.cli_parameters
            assert alias not in (config.append_system_prompt or "")
