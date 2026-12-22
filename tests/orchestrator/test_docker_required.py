"""A configured sandbox must not silently become host execution."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ductor_bot.config import AgentConfig, DockerConfig
from ductor_bot.orchestrator.lifecycle import create_orchestrator, ensure_docker


async def test_setup_failure_blocks_bot_start() -> None:
    with (
        patch("ductor_bot.infra.docker.DockerManager.setup", new=AsyncMock(return_value=None)),
        pytest.raises(RuntimeError, match="Docker is enabled"),
    ):
        await create_orchestrator(AgentConfig(docker=DockerConfig(enabled=True)))


async def test_failed_recovery_does_not_clear_container() -> None:
    orch = MagicMock()
    orch._docker.ensure_running = AsyncMock(return_value=None)
    with pytest.raises(RuntimeError, match="Refusing host"):
        await ensure_docker(orch)
    orch._cli_service.update_docker_container.assert_not_called()
