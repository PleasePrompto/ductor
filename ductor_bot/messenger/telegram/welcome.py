"""Welcome text and compatibility with buttons on existing welcome messages."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ductor_bot.cli.auth import provider_available
from ductor_bot.i18n import t

if TYPE_CHECKING:
    from ductor_bot.cli.auth import AuthResult
    from ductor_bot.config import AgentConfig

_LEGACY_ACTIONS = {"w:1": "know", "w:2": "system", "w:3": "who"}
_PROVIDERS = {
    "claude": "Claude Code",
    "codex": "Codex",
    "gemini": "Gemini",
    "antigravity": "Antigravity",
    "grok": "Grok Build",
    "opencode": "OpenCode",
    "pi": "Pi",
}


def build_welcome_text(
    user_name: str,
    auth_results: dict[str, AuthResult],
    config: AgentConfig,
) -> str:
    """Keep untrusted display names out of file tags, links and button markup."""
    safe_name = "".join(c for c in user_name[:64] if c.isalnum() or c in " .-'\u2019").strip()
    name = f", {safe_name}" if safe_name else ""
    return "\n\n".join(
        (
            t("welcome.header", name=name),
            t("welcome.tagline"),
            _build_auth_block(auth_results, config),
        )
    )


def is_welcome_callback(data: str) -> bool:
    return data.startswith("w:")


def resolve_welcome_callback(data: str) -> str | None:
    action = _LEGACY_ACTIONS.get(data)
    return t(f"welcome.prompt_{action}") if action else None


def get_welcome_button_label(data: str) -> str | None:
    action = _LEGACY_ACTIONS.get(data)
    return t(f"welcome.btn_{action}") if action else None


def _build_auth_block(auth_results: dict[str, AuthResult], config: AgentConfig) -> str:
    providers = [
        label
        for key, label in _PROVIDERS.items()
        if key in auth_results and auth_results[key].is_authenticated
    ]
    if (
        config.provider == "omp"
        and "omp" in auth_results
        and provider_available(config, "omp", auth_results["omp"])
    ):
        return "Oh My Pi · " + t("model.current", model=config.model)
    if not providers:
        return t("welcome.no_auth")
    model = config.model.capitalize() if config.provider == "claude" else config.model
    return t("welcome.auth_line", providers=" + ".join(providers), model=model)
