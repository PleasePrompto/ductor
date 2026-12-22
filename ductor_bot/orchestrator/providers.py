"""Provider/model resolution extracted from the Orchestrator core."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from ductor_bot.cli.auth import provider_available
from ductor_bot.cli.opencode_aliases import expand_opencode_model_alias
from ductor_bot.config import (
    _GEMINI_ALIASES,
    ANTIGRAVITY_MODELS,
    CLAUDE_MODELS,
    GROK_MODELS,
    ModelRegistry,
    get_antigravity_models,
    get_gemini_models,
    get_grok_models,
    get_grok_models_ordered,
    get_opencode_default_model,
    get_opencode_models,
    get_opencode_models_ordered,
    get_opencode_recent_models,
    get_pi_models,
    get_pi_models_ordered,
    set_antigravity_models,
    set_gemini_models,
    set_grok_models,
    set_opencode_models,
    set_pi_models,
)

if TYPE_CHECKING:
    from ductor_bot.cli.auth import AuthResult, AuthStatus
    from ductor_bot.cli.codex_cache import CodexModelCache
    from ductor_bot.cli.codex_cache_observer import CodexCacheObserver
    from ductor_bot.cli.service import CLIService
    from ductor_bot.config import AgentConfig

logger = logging.getLogger(__name__)


def _opencode_default_model() -> str:
    """Return the user's default opencode model (config > recent > discovered)."""
    default = get_opencode_default_model()
    if default:
        return default
    recent = get_opencode_recent_models()
    if recent:
        return recent[0]
    ordered = get_opencode_models_ordered()
    return ordered[0] if ordered else ""


class ProviderManager:
    """Owns provider authentication state, model resolution, and provider metadata.

    Extracted from ``Orchestrator`` to keep the core slim.
    """

    def __init__(
        self,
        config: AgentConfig,
        *,
        codex_cache_fn: Callable[[], CodexModelCache | None] | None = None,
    ) -> None:
        self._config = config
        self._models = ModelRegistry()
        self._known_model_ids: frozenset[str] = frozenset()
        self._available_providers: frozenset[str] = frozenset()
        self._gemini_api_key_mode: bool | None = None
        self._codex_cache_fn = codex_cache_fn
        self.refresh_known_model_ids()

    # -- Public properties ----------------------------------------------------

    @property
    def models(self) -> ModelRegistry:
        """Public access to the model registry."""
        return self._models

    @property
    def available_providers(self) -> frozenset[str]:
        """The set of authenticated provider names."""
        return self._available_providers

    @property
    def gemini_api_key_mode(self) -> bool:
        """Return cached Gemini API-key mode status."""
        if self._gemini_api_key_mode is None:
            from ductor_bot.cli.auth import gemini_uses_api_key_mode

            self._gemini_api_key_mode = gemini_uses_api_key_mode()
        return self._gemini_api_key_mode

    @property
    def active_provider_name(self) -> str:
        """Human-readable name for the active CLI provider."""
        _model, provider = self.resolve_runtime_target(self._config.model)
        if provider == "claude":
            return "Claude Code"
        if provider == "gemini":
            return "Gemini"
        if provider == "antigravity":
            return "Antigravity"
        if provider == "grok":
            return "Grok Build"
        return {"opencode": "OpenCode", "omp": "Oh My Pi", "pi": "Pi"}.get(provider, "Codex")

    # -- Auth / init ----------------------------------------------------------

    def apply_auth_results(
        self,
        auth_results: dict[str, AuthResult],
        *,
        auth_status_enum: type[AuthStatus],
        cli_service: CLIService,
    ) -> None:
        """Log provider auth states and update the runtime provider set."""
        authenticated = auth_status_enum.AUTHENTICATED
        installed = auth_status_enum.INSTALLED

        for provider, result in auth_results.items():
            if provider == "omp" and result.status == installed:
                logger.info("Oh My Pi installed, login checked by the CLI at execution")
            elif result.status == authenticated:
                logger.info("Provider [%s]: authenticated", provider)
            elif result.status == installed:
                logger.warning("Provider [%s]: installed but NOT authenticated", provider)
            else:
                logger.info("Provider [%s]: not found", provider)

        self._available_providers = frozenset(
            name
            for name, res in auth_results.items()
            if provider_available(self._config, name, res)
        )
        cli_service.update_available_providers(self._available_providers)

    def init_gemini_state(self, paths_workspace: object) -> None:
        """Cache Gemini API-key mode and trust workspace once at startup."""
        from ductor_bot.cli.auth import gemini_uses_api_key_mode

        self._gemini_api_key_mode = gemini_uses_api_key_mode()
        if "gemini" in self._available_providers:
            from ductor_bot.cli.gemini_utils import trust_workspace

            trust_workspace(paths_workspace)  # type: ignore[arg-type]

    # -- Model resolution -----------------------------------------------------

    def on_gemini_models_refresh(self, models: tuple[str, ...]) -> None:
        """Callback for GeminiCacheObserver: update model registry."""
        set_gemini_models(frozenset(models))
        self.refresh_known_model_ids()
        self._gemini_api_key_mode = None  # Invalidate to re-check on next access

    def on_antigravity_models_refresh(self, models: tuple[str, ...]) -> None:
        """Callback for AntigravityCacheObserver: update model registry."""
        set_antigravity_models(frozenset(models))
        self.refresh_known_model_ids()

    def on_grok_models_refresh(self, models: tuple[str, ...]) -> None:
        """Callback for GrokCacheObserver: update model registry."""
        set_grok_models(models)
        self.refresh_known_model_ids()

    def on_opencode_models_refresh(self, models: tuple[str, ...]) -> None:
        """Callback for OpencodeCacheObserver: update model registry."""
        set_opencode_models(models)
        self.refresh_known_model_ids()

    def on_pi_models_refresh(self, models: tuple[str, ...]) -> None:
        """Callback for PiCacheObserver: update model registry."""
        set_pi_models(models)
        self.refresh_known_model_ids()

    def refresh_gemini_api_key_mode(self) -> bool:
        """Re-read ``~/.gemini/settings.json`` and update the cache.

        Allows runtime auth-mode flips (e.g. user switches from API-key to
        OAuth in Gemini CLI) without a ductor restart.
        """
        from ductor_bot.cli.auth import gemini_uses_api_key_mode

        self._gemini_api_key_mode = gemini_uses_api_key_mode()
        return self._gemini_api_key_mode

    def refresh_known_model_ids(self) -> None:
        """Refresh directive-known model IDs from dynamic provider registries."""
        self._known_model_ids = (
            CLAUDE_MODELS
            | ANTIGRAVITY_MODELS
            | GROK_MODELS
            | _GEMINI_ALIASES
            | get_gemini_models()
            | get_antigravity_models()
            | get_grok_models()
            | get_opencode_models()
            | get_pi_models()
            | frozenset(self._config.codex_local_models)
            | frozenset(self._config.omp_models)
        )

    def resolve_runtime_target(self, requested_model: str | None = None) -> tuple[str, str]:
        """Resolve requested model to the effective ``(model, provider)`` pair."""
        model_name = requested_model or self._config.model
        return model_name, self._models.resolve_provider(
            model_name, default_model=self._config.model, provider=self._config.provider
        )

    def is_known_model(self, candidate: str) -> bool:
        """Return True if *candidate* is a recognized model ID for any provider."""
        candidate = expand_opencode_model_alias(candidate)
        if candidate in self._known_model_ids:
            return True
        if "/" in candidate and ModelRegistry.provider_for(candidate) == "opencode":
            return True
        codex = self._codex_cache_fn() if self._codex_cache_fn else None
        return bool(codex and codex.validate_model(candidate))

    def default_model_for_provider(self, provider: str) -> str:  # noqa: C901, PLR0911
        """Return the default model ID for a provider, or empty string if unknown."""
        if provider == "claude":
            return self._config.model if self._config.provider == "claude" else "sonnet"
        if provider == "grok":
            return self._config.model if self._config.provider == "grok" else "grok-4.5"
        if provider == "opencode":
            return _opencode_default_model()
        if provider == "omp":
            return next(iter(self._config.omp_models), "")
        if provider == "pi":
            if self._config.provider == "pi":
                return self._config.model
            ordered = get_pi_models_ordered()
            return ordered[0] if ordered else ""
        if provider == "codex":
            codex = self._codex_cache_fn() if self._codex_cache_fn else None
            if codex:
                for m in codex.models:
                    if m.is_default:
                        return m.id
        # Gemini and Codex without a cached default fall through to "".
        return {"antigravity": "antigravity-default"}.get(provider, "")

    def resolve_session_directive(self, key: str) -> tuple[str, str] | None:
        """Resolve a ``@key`` directive to ``(provider, model)`` or ``None``.

        Handles three cases:
        - provider name (``@codex``) -> (provider, default_model)
        - known model   (``@opus``)  -> (inferred_provider, model)
        - unknown                    -> None
        """
        canonical_key = expand_opencode_model_alias(key)
        if canonical_key != key:
            return "opencode", canonical_key
        if key == "omp" and not self._config.omp_models:
            return None
        if key in ("claude", "codex", "gemini", "antigravity", "grok", "opencode", "omp", "pi"):
            return key, self.default_model_for_provider(key)
        if self.is_known_model(key):
            provider = self._models.provider_for(key)
            return provider, key
        return None

    # -- Provider metadata for API --------------------------------------------

    def build_provider_info(
        self,
        codex_cache_obs: CodexCacheObserver | None = None,
    ) -> list[dict[str, object]]:
        """Build provider metadata for the API auth_ok response.

        Only includes authenticated providers.
        """
        provider_meta: dict[str, tuple[str, str]] = {
            "claude": ("Claude Code", "#F97316"),
            "gemini": ("Gemini", "#8B5CF6"),
            "codex": ("Codex", "#10B981"),
            "antigravity": ("Antigravity", "#3B82F6"),
            "grok": ("Grok Build", "#111827"),
            "opencode": ("OpenCode", "#22C55E"),
            "omp": ("Oh My Pi", "#E9752D"),
            "pi": ("Pi", "#F59E0B"),
        }
        providers: list[dict[str, object]] = []
        for pid in sorted(self._available_providers):
            name, color = provider_meta.get(pid, (pid.title(), "#A1A1AA"))
            models: list[str]
            if pid == "claude":
                models = sorted(CLAUDE_MODELS)
            elif pid == "gemini":
                gemini = get_gemini_models()
                models = sorted(gemini) if gemini else sorted(_GEMINI_ALIASES)
            elif pid == "codex":
                cache = codex_cache_obs.get_cache() if codex_cache_obs else None
                models = [m.id for m in cache.models] if cache and cache.models else []
                models.extend(self._config.codex_local_models)
            elif pid == "antigravity":
                antigravity = get_antigravity_models()
                models = sorted(antigravity) if antigravity else sorted(ANTIGRAVITY_MODELS)
            elif pid == "grok":
                models = list(get_grok_models_ordered())
            elif pid == "omp":
                models = list(self._config.omp_models)
            elif pid == "opencode":
                models = list(get_opencode_models_ordered())
            elif pid == "pi":
                models = list(get_pi_models_ordered())
            else:
                models = []
            providers.append({"id": pid, "name": name, "color": color, "models": models})
        return providers
