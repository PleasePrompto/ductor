"""Tests for welcome screen builder: text, auth status, keyboard, callbacks."""

from __future__ import annotations

import pytest

from ductor_bot.cli.auth import AuthResult, AuthStatus
from ductor_bot.config import AgentConfig

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auth(provider: str, *, authenticated: bool = True) -> AuthResult:
    """Build an AuthResult with the given auth state."""
    status = AuthStatus.AUTHENTICATED if authenticated else AuthStatus.NOT_FOUND
    return AuthResult(provider=provider, status=status)


def _config(**overrides: object) -> AgentConfig:
    """Build an AgentConfig with sensible defaults, applying *overrides*."""
    defaults: dict[str, object] = {
        "telegram_token": "test:token",
        "allowed_user_ids": [1],
        "provider": "claude",
        "model": "opus",
        "reasoning_effort": "medium",
    }
    defaults.update(overrides)
    return AgentConfig(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# build_welcome_text
# ---------------------------------------------------------------------------


class TestBuildWelcomeText:
    def test_both_providers_authenticated(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        auth_results = {
            "claude": _auth("claude"),
            "codex": _auth("codex"),
        }
        text = build_welcome_text("Alice", auth_results, _config(model="sonnet"))

        assert "Welcome to ductor, Alice!" in text
        assert "Claude Code + Codex authenticated" in text
        assert "Sonnet" in text

    def test_only_claude_authenticated(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        auth_results = {
            "claude": _auth("claude"),
            "codex": _auth("codex", authenticated=False),
        }
        text = build_welcome_text("Bob", auth_results, _config(model="haiku"))

        assert "Claude Code authenticated" in text
        assert "Haiku" in text
        assert "Codex authenticated" not in text

    def test_only_codex_authenticated(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        auth_results = {
            "claude": _auth("claude", authenticated=False),
            "codex": _auth("codex"),
        }
        cfg = _config(model="gpt-5.2-codex", provider="codex", reasoning_effort="high")
        text = build_welcome_text("Carol", auth_results, cfg)

        assert "Codex authenticated" in text
        assert "gpt-5.2-codex" in text

    def test_only_gemini_authenticated(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        auth_results = {
            "claude": _auth("claude", authenticated=False),
            "codex": _auth("codex", authenticated=False),
            "gemini": _auth("gemini"),
        }
        cfg = _config(model="gemini-2.5-pro", provider="gemini")
        text = build_welcome_text("Gina", auth_results, cfg)

        assert "Gemini authenticated" in text
        assert "gemini-2.5-pro" in text

    def test_no_providers_authenticated(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        auth_results = {
            "claude": _auth("claude", authenticated=False),
            "codex": _auth("codex", authenticated=False),
        }
        text = build_welcome_text("Dave", auth_results, _config())

        assert "Sign in" in text
        assert "/start" in text

    def test_empty_auth_results(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        text = build_welcome_text("Eve", {}, _config())

        assert "Sign in" in text

    def test_user_name_present(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        text = build_welcome_text("Zara", {}, _config())
        assert "Welcome to ductor, Zara!" in text

    def test_user_name_empty(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        text = build_welcome_text("", {}, _config())
        assert "Welcome to ductor!" in text
        assert "Welcome to ductor, " not in text

    def test_static_content_present(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        text = build_welcome_text("X", {}, _config())

        assert "/menu" in text
        assert "Send a task" in text

    def test_antigravity_and_grok_are_shown(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        results = {name: _auth(name) for name in ("antigravity", "grok")}
        text = build_welcome_text("Alex", results, _config())
        assert "Antigravity + Grok Build" in text

    def test_name_cannot_introduce_file_tags_or_links(self) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        text = build_welcome_text("<file:/tmp/example> [Open](https://example.test)", {}, _config())
        assert "<file:" not in text
        assert "[Open]" not in text

    @pytest.mark.parametrize(
        ("model", "expected_fragment"),
        [
            ("opus", "Opus"),
            ("sonnet", "Sonnet"),
            ("haiku", "Haiku"),
        ],
    )
    def test_model_capitalized_in_claude_auth_block(
        self,
        model: str,
        expected_fragment: str,
    ) -> None:
        from ductor_bot.messenger.telegram.welcome import build_welcome_text

        auth_results = {"claude": _auth("claude")}
        text = build_welcome_text("U", auth_results, _config(model=model))

        assert expected_fragment in text


# ---------------------------------------------------------------------------
# _build_auth_block (internal, tested indirectly via build_welcome_text above
# and directly below for targeted coverage)
# ---------------------------------------------------------------------------


class TestBuildAuthBlock:
    def test_both_ok_mentions_both_providers(self) -> None:
        from ductor_bot.messenger.telegram.welcome import _build_auth_block

        auth_results = {
            "claude": _auth("claude"),
            "codex": _auth("codex"),
        }
        block = _build_auth_block(auth_results, _config(model="opus"))

        assert "Claude Code + Codex" in block
        assert "Opus" in block

    def test_codex_only_shows_model(self) -> None:
        from ductor_bot.messenger.telegram.welcome import _build_auth_block

        auth_results = {
            "claude": _auth("claude", authenticated=False),
            "codex": _auth("codex"),
        }
        cfg = _config(model="gpt-5.1-codex-mini", provider="codex", reasoning_effort="low")
        block = _build_auth_block(auth_results, cfg)

        assert "Codex authenticated" in block
        assert "gpt-5.1-codex-mini" in block

    def test_claude_missing_from_dict(self) -> None:
        from ductor_bot.messenger.telegram.welcome import _build_auth_block

        auth_results: dict[str, AuthResult] = {"codex": _auth("codex")}
        block = _build_auth_block(auth_results, _config(provider="codex"))

        assert "Codex authenticated" in block

    def test_codex_missing_from_dict(self) -> None:
        from ductor_bot.messenger.telegram.welcome import _build_auth_block

        auth_results: dict[str, AuthResult] = {"claude": _auth("claude")}
        block = _build_auth_block(auth_results, _config(model="sonnet"))

        assert "Claude Code authenticated" in block
        assert "Sonnet" in block


# ---------------------------------------------------------------------------
# is_welcome_callback
# ---------------------------------------------------------------------------


class TestIsWelcomeCallback:
    @pytest.mark.parametrize("data", ["w:1", "w:2", "w:3"])
    def test_valid_welcome_data(self, data: str) -> None:
        from ductor_bot.messenger.telegram.welcome import is_welcome_callback

        assert is_welcome_callback(data) is True

    @pytest.mark.parametrize("data", ["w:999", "w:"])
    def test_valid_prefix_unknown_key(self, data: str) -> None:
        from ductor_bot.messenger.telegram.welcome import is_welcome_callback

        assert is_welcome_callback(data) is True

    @pytest.mark.parametrize(
        "data",
        [
            "ms:p:claude",
            "Yes",
            "",
            "welcome:1",
            "W:1",
            "x:1",
        ],
    )
    def test_non_welcome_data(self, data: str) -> None:
        from ductor_bot.messenger.telegram.welcome import is_welcome_callback

        assert is_welcome_callback(data) is False


# ---------------------------------------------------------------------------
# resolve_welcome_callback
# ---------------------------------------------------------------------------


class TestResolveWelcomeCallback:
    @pytest.mark.parametrize(
        ("key", "expected_substring"),
        [
            ("w:1", "ductor"),
            ("w:2", "system"),
            ("w:3", "introduce"),
        ],
    )
    def test_known_keys_return_prompt(self, key: str, expected_substring: str) -> None:
        from ductor_bot.messenger.telegram.welcome import resolve_welcome_callback

        result = resolve_welcome_callback(key)
        assert result is not None
        assert expected_substring in result.lower()

    def test_unknown_key_returns_none(self) -> None:
        from ductor_bot.messenger.telegram.welcome import resolve_welcome_callback

        assert resolve_welcome_callback("w:99") is None

    def test_non_welcome_key_returns_none(self) -> None:
        from ductor_bot.messenger.telegram.welcome import resolve_welcome_callback

        assert resolve_welcome_callback("ms:p:claude") is None

    def test_empty_string_returns_none(self) -> None:
        from ductor_bot.messenger.telegram.welcome import resolve_welcome_callback

        assert resolve_welcome_callback("") is None

    def test_resolved_prompts_are_non_empty_strings(self) -> None:
        from ductor_bot.messenger.telegram.welcome import (
            resolve_welcome_callback,
        )

        for key in ("w:1", "w:2", "w:3"):
            result = resolve_welcome_callback(key)
            assert isinstance(result, str)
            assert len(result) > 0
