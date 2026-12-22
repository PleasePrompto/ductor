"""Opt-in operator bindings use exact topic IDs and never trust callback paths."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import Message

from ductor_bot.cli.types import AgentRequest
from ductor_bot.config import AgentConfig
from ductor_bot.errors import WorkspaceError
from ductor_bot.messenger.telegram.app import TelegramBot
from ductor_bot.orchestrator.core import Orchestrator
from ductor_bot.session.key import SessionKey
from ductor_bot.workspace.paths import DuctorPaths

_KEY = SessionKey.telegram(-77, 42)


@pytest.fixture
def orch(tmp_path: Path) -> Orchestrator:
    repo = tmp_path / "repo"
    repo.mkdir()
    config = AgentConfig(
        telegram_token="42:local-test",
        allowed_user_ids=[1, 2],
        telegram_operator_ids=[1, 2],
        allowed_group_ids=[-77, -78],
        group_mention_only=False,
        project_picker_enabled=True,
        project_roots={"My project": str(repo), "-78:43": str(tmp_path)},
    )
    paths = DuctorPaths(tmp_path / "home")
    paths.workspace.mkdir(parents=True)
    return Orchestrator(config, paths)


def test_picker_ignores_names_and_general(orch: Orchestrator) -> None:
    orch._sessions.set_topic_name_resolver(lambda _chat, _topic: "My project")
    for key in (
        SessionKey.telegram(-77),
        SessionKey.telegram(-77, 1),
        SessionKey.telegram(1, 42),
        SessionKey.telegram(-99, 42),
    ):
        assert orch.topic_projects.choices(key) == {}
    assert "-78:43" not in orch.topic_projects.choices(_KEY)
    assert (
        orch.topic_projects.resolve(SessionKey.telegram(-78, 43))
        == orch.config.project_roots["-78:43"]
    )
    with pytest.raises(WorkspaceError, match="/repo"):
        orch._resolve_request_working_dir(AgentRequest(prompt="test", chat_id=-77, topic_id=42))


async def test_exact_persistence_and_session_reset(orch: Orchestrator) -> None:
    previous = SessionKey.telegram(-78, 42)
    for key in (_KEY, previous):
        session, _ = await orch._sessions.resolve_session(key)
        session.session_id = "old"
        await orch._sessions.update_session(session)
    repo = orch.config.project_roots["My project"]
    await orch.topic_projects.choose(_KEY, "My project", repo)
    restarted = Orchestrator(orch.config, orch.paths)
    assert restarted.topic_projects.resolve(_KEY) == repo
    assert restarted.topic_projects.resolve(previous) is None
    assert not (await restarted._sessions.get_active(_KEY)).session_id
    assert (await restarted._sessions.get_active(previous)).session_id == "old"
    assert (
        restarted._resolve_request_working_dir(
            AgentRequest(prompt="test", chat_id=-77, topic_id=42)
        )
        == repo
    )
    await restarted.topic_projects.choose(_KEY, "", str(orch.paths.workspace))
    assert restarted.topic_projects.resolve(_KEY) == str(orch.paths.workspace)


async def test_changed_catalogue_or_symlink_requires_reselection(
    orch: Orchestrator, tmp_path: Path
) -> None:
    alias = "My project"
    original = orch.config.project_roots[alias]
    await orch.topic_projects.choose(_KEY, alias, original)
    orch.config.project_roots[alias] = str(tmp_path)
    assert orch.topic_projects.resolve(_KEY) is None
    with pytest.raises(WorkspaceError, match="unavailable"):
        await orch.topic_projects.choose(_KEY, alias, original)
    orch.config.project_roots[alias] = original
    await asyncio.to_thread(Path(original).rmdir)
    await asyncio.to_thread(Path(original).symlink_to, tmp_path, target_is_directory=True)
    assert orch.topic_projects.resolve(_KEY) is None
    with pytest.raises(WorkspaceError, match="unavailable"):
        await orch.topic_projects.choose(_KEY, "evil", str(tmp_path))


def _message(mid: int, text: str, user: int = 1) -> dict[str, object]:
    return {
        "message_id": mid,
        "chat": {"id": -77, "type": "supergroup", "is_forum": True},
        "from": {"id": user, "first_name": "User", "is_bot": False},
        "date": 100,
        "text": text,
        "message_thread_id": 42,
        "is_topic_message": True,
    }


@pytest.mark.parametrize("text", ["/repo", "/folder", "inspect the project"])
async def test_dispatcher_holds_only_ordinary_message_and_checks_actor(
    orch: Orchestrator, text: str
) -> None:
    app = TelegramBot(orch.config)
    app._orchestrator = orch
    menu = _message(100, "choose", 42)
    try:
        with (
            patch.object(AiohttpSession, "make_request", new_callable=AsyncMock) as send,
            patch.object(app, "_on_message", new_callable=AsyncMock) as execute,
        ):
            send.return_value = Message.model_validate(menu)
            await app.dispatcher.feed_raw_update(
                app.bot_instance, {"update_id": 1, "message": _message(1, text)}
            )
            execute.assert_not_awaited()
            send.assert_awaited_once()
            keyboard = send.call_args.args[1].reply_markup.inline_keyboard
            selected = keyboard[1][0]
            assert selected.text == "My project"
            assert selected.callback_data.startswith("project:")
            assert len(selected.callback_data.encode()) <= 64
            for index, uid in enumerate((2, 1, 1), start=2):
                query = {
                    "id": str(index),
                    "from": {"id": uid, "is_bot": False, "first_name": "User"},
                    "message": menu,
                    "chat_instance": "test",
                    "data": selected.callback_data,
                }
                await app.dispatcher.feed_raw_update(
                    app.bot_instance, {"update_id": index, "callback_query": query}
                )
                if uid == 2:
                    assert orch.topic_projects.resolve(_KEY) is None
            assert orch.topic_projects.resolve(_KEY) == orch.config.project_roots["My project"]
            if text.startswith("/"):
                execute.assert_not_awaited()
            else:
                execute.assert_awaited_once()
                assert execute.call_args.args[0].text == text
    finally:
        await app.bot_instance.session.close()


@pytest.mark.parametrize("text", ["/persona", "begin work"])
async def test_project_and_persona_choices_share_one_held_message(
    orch: Orchestrator, text: str
) -> None:
    config = AgentConfig.model_validate(
        {
            **orch.config.model_dump(),
            "personas": {"reviewer": "Do a careful review."},
            "persona_prompt": True,
        }
    )
    app = TelegramBot(config)
    app._orchestrator = Orchestrator(config, orch.paths)
    menu = _message(100, "choose", 42)
    try:
        with (
            patch.object(AiohttpSession, "make_request", new_callable=AsyncMock) as send,
            patch.object(app, "_on_message", new_callable=AsyncMock) as execute,
        ):
            send.return_value = Message.model_validate(menu)
            await app.dispatcher.feed_raw_update(
                app.bot_instance, {"update_id": 1, "message": _message(1, text)}
            )
            expected = ["persona"] if text == "/persona" else ["project", "persona"]
            for index, kind in enumerate(expected, start=2):
                execute.assert_not_awaited()
                button = send.call_args.args[1].reply_markup.inline_keyboard[1][0]
                assert button.callback_data.startswith(kind + ":")
                assert "reviewer" not in button.callback_data
                query = {
                    "id": str(index),
                    "from": {"id": 1, "first_name": "User", "is_bot": False},
                    "message": menu,
                    "chat_instance": "test",
                    "data": button.callback_data,
                }
                await app.dispatcher.feed_raw_update(
                    app.bot_instance, {"update_id": index, "callback_query": query}
                )
            assert (await app._orch._sessions.get_active(_KEY)).persona == "reviewer"
            if text == "/persona":
                execute.assert_not_awaited()
            else:
                execute.assert_awaited_once()
                assert execute.call_args.args[0].text == text
    finally:
        await app.bot_instance.session.close()
