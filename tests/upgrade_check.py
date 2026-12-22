"""Run against installed wheels in an isolated CI home, before and after upgrade."""

from __future__ import annotations

import asyncio
import json
import sys
from importlib.metadata import version
from pathlib import Path

import pydantic

import ductor_bot
from ductor_bot.__main__ import load_config
from ductor_bot.config import AgentConfig
from ductor_bot.session.key import SessionKey
from ductor_bot.session.manager import SessionManager
from ductor_bot.workspace.paths import resolve_paths


async def check_install(phase: str, expected: str) -> None:
    assert ductor_bot.__version__ == version("ductor") == expected
    paths = resolve_paths()
    assert paths.ductor_home == Path.home() / ".ductor"
    key = SessionKey("tg", -10012345, 28)
    if phase == "before":
        assert not paths.ductor_home.exists()
        paths.config_dir.mkdir(parents=True)
        existing = {
            "ductor_home": str(paths.ductor_home),
            "allowed_user_ids": [12345],
            "language": "de",
            "personal_extension": {"preserve": True},
        }
        paths.config_path.write_text(json.dumps(existing), encoding="utf-8")
    config = load_config()
    sessions = SessionManager(paths.sessions_path, config)
    files = (
        paths.mainmemory_path,
        paths.env_file,
        paths.workspace / "tools" / "personal.py",
        paths.workspace / "notes.md",
    )
    if phase == "before":
        session, _ = await sessions.resolve_session(key)
        session.session_id = "preserved-session"
        await sessions.update_session(session, tokens=42)
        for file in files:
            file.write_text("# preserved user data\n", encoding="utf-8")
        return

    assert phase == "after"
    assert config.allowed_user_ids == [12345]
    merged = json.loads(paths.config_path.read_text(encoding="utf-8"))
    assert merged["language"] == "de"
    assert merged["personal_extension"] == {"preserve": True}
    assert "cli_cwd" in merged
    saved = await sessions.get_active(key)
    assert saved
    assert saved.session_id == "preserved-session"
    assert saved.total_tokens == 42
    for file in files:
        assert file.read_text(encoding="utf-8") == "# preserved user data\n"
    tools = paths.workspace / "tools" / "task_tools" / "_shared.py"
    assert "internal.token" in tools.read_text(encoding="utf-8")
    package = Path(ductor_bot.__file__).parent
    assert (package / "messenger/telegram/ductor_images/logo_text.png").is_file()
    assert (package / "_Dockerfile.sandbox").is_file()
    await check_telegram(config)


async def check_telegram(config: AgentConfig) -> None:
    """Exercise Telegram's first import on the upgraded wheel without starting polling."""
    original_fail_fast = pydantic.FailFast
    from ductor_bot.messenger.telegram.app import TelegramBot

    assert pydantic.FailFast is original_fail_fast
    from aiogram.types import RichTextBold, RichTextUnion

    rich_text = pydantic.TypeAdapter(RichTextUnion)
    valid = rich_text.validate_python(["hello", {"type": "bold", "text": "world"}])
    assert valid == ["hello", RichTextBold(text="world")]
    try:
        rich_text.validate_python([{}, {}, {}])
    except pydantic.ValidationError as exc:
        error_count = exc.error_count()
    else:
        raise AssertionError("Invalid rich text passed validation")
    assert error_count == 1

    config.telegram_token = "123456:local-test"
    bot = TelegramBot(config)
    try:
        assert {"message", "callback_query"} <= set(bot.dispatcher.resolve_used_update_types())
    finally:
        await bot.bot_instance.session.close()


if __name__ == "__main__":
    asyncio.run(check_install(*sys.argv[1:]))
