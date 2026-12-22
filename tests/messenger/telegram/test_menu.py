"""Navigation invariants across supported languages."""

from __future__ import annotations

import pytest

from ductor_bot import i18n
from ductor_bot.commands import get_bot_commands
from ductor_bot.i18n.loader import TranslationStore
from ductor_bot.messenger.telegram.menu import (
    CAPTION_LIMIT,
    MENU_PREFIX,
    help_keyboard,
    help_text,
    menu_keyboard,
    picker_commands,
)


@pytest.mark.parametrize("language", i18n.LANGUAGES)
def test_menu_is_compact_and_keeps_commands_discoverable(language, monkeypatch):
    monkeypatch.setattr(i18n, "_store", TranslationStore(language))
    actions = set()
    for keyboard in (
        menu_keyboard(),
        menu_keyboard("private"),
        menu_keyboard("account"),
        help_keyboard(),
    ):
        for row in keyboard.inline_keyboard:
            assert len(row) == 2
            for button in row:
                assert 0 < len(button.text) <= 16
                if button.url:
                    assert button.url == "https://github.com/PleasePrompto/ductor"
                    continue
                assert button.callback_data
                assert len(button.callback_data.encode()) <= 64
                assert button.callback_data.startswith(MENU_PREFIX)
                actions.add(button.callback_data.removeprefix(MENU_PREFIX))

    reference = help_text()
    assert len(reference) <= CAPTION_LIMIT
    assert len(help_text("account")) <= CAPTION_LIMIT
    assert "/account" in help_text("account")
    assert "/skills" in help_text("private")
    picker = [item.command for item in picker_commands()]
    assert picker[0] == "menu"
    assert {"stop", "interrupt", "help"} <= set(picker)
    assert {"showfiles", "status", "model", "effort", "help"} <= actions
    for cmd, _description in get_bot_commands():
        assert cmd in picker or cmd in actions
        assert f"/{cmd} " in reference


def test_private_help_mentions_only_enabled_setup_commands() -> None:
    from ductor_bot.config import AgentConfig

    config = AgentConfig(
        allowed_user_ids=[1],
        telegram_operator_ids=[1],
        personas={"writer": "Explain key terms."},
        project_picker_enabled=True,
        project_roots={"work": "~/work"},
    )
    for command in ("/persona", "/repo", "/folder"):
        assert command in help_text("private", config=config)
        assert command not in help_text("public", config=config)
        assert command not in help_text("private", config=AgentConfig())
