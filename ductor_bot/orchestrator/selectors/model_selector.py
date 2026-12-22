"""Interactive model selector wizard for Telegram inline keyboards."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ductor_bot.cli.auth import check_all_auth, provider_available
from ductor_bot.cli.opencode_aliases import shorten_opencode_model_id
from ductor_bot.config import (
    ANTIGRAVITY_MODELS_ORDERED,
    CLAUDE_MODELS_ORDERED,
    CODEX_SUPPORTED_EFFORTS_FALLBACK,
    STATIC_EFFORTS,
    get_antigravity_models,
    get_gemini_models,
    get_grok_models_ordered,
    get_opencode_default_model,
    get_opencode_models_ordered,
    get_opencode_recent_models,
    update_config_file_async,
)
from ductor_bot.i18n import t
from ductor_bot.multiagent.registry import update_agent_fields
from ductor_bot.orchestrator.selectors.models import (
    Button,
    ButtonGrid,
    ModelBrowserState,
    SelectorResponse,
)

if TYPE_CHECKING:
    from ductor_bot.cli.codex_cache import CodexModelCache
    from ductor_bot.orchestrator.core import Orchestrator
    from ductor_bot.session import SessionData
    from ductor_bot.session.key import SessionKey

logger = logging.getLogger(__name__)

MS_PREFIX = "ms:"


def _split_prefixed_model_id(model_id: str, prefix: str) -> tuple[str, str] | None:
    """Split ``<prefix>/<provider>/<model>`` without importing feature modules."""
    if not model_id.startswith(prefix):
        return None
    rest = model_id[len(prefix) :]
    provider, sep, model = rest.partition("/")
    if not sep or not provider or not model:
        return None
    return provider, model


def _get_pi_models_ordered() -> tuple[str, ...]:
    """Pi models appear when the optional Pi provider integration is present."""
    from ductor_bot import config as config_module

    getter = getattr(config_module, "get_pi_models_ordered", None)
    if getter is None:
        return ()
    return tuple(getter())


_EFFORT_LABELS: dict[str, str] = {
    "none": "None",
    "minimal": "Minimal",
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "XHigh",
    "max": "Max",
}


@dataclass(frozen=True)
class _SwitchSummaryContext:
    old_model: str
    new_model: str
    old_provider: str
    new_provider: str
    provider_changed: bool
    reasoning_effort: str | None
    effort_only: bool
    resume_session_id: str
    resume_message_count: int


def _resume_state_for_provider(session: SessionData | None, provider: str) -> tuple[str, int]:
    """Return (session_id, message_count) for provider if resumable history exists."""
    if session is None:
        return "", 0
    provider_data = session.provider_sessions.get(provider)
    if provider_data is None or provider_data.message_count <= 0:
        return "", 0
    return provider_data.session_id, provider_data.message_count


def _format_resume_hint(session_id: str, message_count: int, model_id: str) -> str:
    """Build post-switch resume hint text."""
    message_label = t("model.resume_msg_one") if message_count == 1 else t("model.resume_msg_other")
    sid_display = session_id or "pending"
    return "\n" + t(
        "model.resume_hint",
        sid=sid_display,
        count=message_count,
        label=message_label,
        model=model_id,
    )


def _build_switch_summary(ctx: _SwitchSummaryContext) -> str:
    """Build user-facing model switch summary text."""
    parts: list[str] = [t("model.switched")]
    if ctx.old_model == ctx.new_model:
        parts.append(t("model.model_line", model=ctx.new_model))
    else:
        parts.append(t("model.model_change", old=ctx.old_model, new=ctx.new_model))
    if ctx.provider_changed:
        parts.append(t("model.provider_change", old=ctx.old_provider, new=ctx.new_provider))
    if ctx.reasoning_effort:
        parts.append(t("model.reasoning_line", effort=ctx.reasoning_effort))
    if ctx.old_model != ctx.new_model and ctx.resume_message_count > 0:
        parts.append(
            _format_resume_hint(
                ctx.resume_session_id,
                ctx.resume_message_count,
                ctx.new_model,
            )
        )
    if ctx.effort_only:
        parts.append("\n" + t("model.effort_updated", effort=ctx.reasoning_effort))
    return "\n".join(parts)


def _supported_efforts(orch: Orchestrator, model_id: str) -> tuple[str, ...]:
    """Return the reasoning-effort levels supported by *model_id*'s provider.

    Claude accepts a fixed set (incl. ``max``). Codex uses the live model
    cache when available, else a fallback constant so ``max`` is still
    rejected. Other static provider levels come from the shared CLI configuration.
    """
    provider = orch.models.provider_for(model_id)
    if provider in STATIC_EFFORTS:
        return STATIC_EFFORTS[provider]
    if provider == "codex":
        if model_id in orch.config.codex_local_models:
            return ()
        codex_cache = (
            orch._observers.codex_cache_obs.get_cache() if orch._observers.codex_cache_obs else None
        )
        model_info = codex_cache.get_model(model_id) if codex_cache else None
        if model_info is not None:
            return tuple(model_info.supported_efforts)
        return CODEX_SUPPORTED_EFFORTS_FALLBACK
    return ()


def _validate_reasoning_effort(
    orch: Orchestrator,
    model_id: str,
    reasoning_effort: str | None,
) -> str | None:
    """Return a user-facing error when the effort is unsupported by the provider.

    Only providers with a known effort selector accept effort changes.
    """
    if not reasoning_effort:
        return None
    provider = orch.models.provider_for(model_id)
    if provider != "codex" and provider not in STATIC_EFFORTS:
        return None

    supported = _supported_efforts(orch, model_id)
    if reasoning_effort in supported:
        return None

    supported_display = ", ".join(supported) if supported else "none"
    return (
        f"Invalid reasoning effort `{reasoning_effort}` for `{model_id}`. "
        f"Supported: {supported_display}."
    )


# Built-in Gemini aliases accepted by the Gemini CLI as `--model` values.
# `auto` lets the CLI pick the best model per request; `pro`/`flash`/`flash-lite`
# select the latest model of that tier without pinning a specific version.
_GEMINI_ALIAS_ORDER: tuple[str, ...] = ("auto", "pro", "flash", "flash-lite")


def _gemini_models_for_selector() -> list[str]:
    """Return Gemini built-in aliases, then models discovered from the CLI files."""
    models = sorted(get_gemini_models())
    # Prefer stable models before previews in the selector.
    stable = [model for model in models if "preview" not in model]
    preview = [model for model in models if "preview" in model]
    return [*_GEMINI_ALIAS_ORDER, *stable, *preview]


def _antigravity_models_for_selector() -> list[str]:
    """Return the agy default, then models discovered from ``agy models``."""
    discovered = sorted(get_antigravity_models())
    return [*ANTIGRAVITY_MODELS_ORDERED, *discovered]


def _button_label(model_id: str) -> str:
    """Compact button label while preserving identity in callback data."""
    return model_id.removeprefix("gemini-").removeprefix("auto-")


def _rows_of(buttons: list[Button], *, per_row: int = 2) -> list[list[Button]]:
    """Split buttons into rows of at most *per_row* (readability on mobile)."""
    return [buttons[i : i + per_row] for i in range(0, len(buttons), per_row)]


def _chunk_buttons(
    model_ids: list[str],
    *,
    columns: int = 2,
    label_fn: Callable[[str], str] | None = None,
) -> list[list[Button]]:
    rows: list[list[Button]] = []
    for index in range(0, len(model_ids), columns):
        chunk = model_ids[index : index + columns]
        rows.append(
            [
                Button(
                    text=label_fn(model_id) if label_fn else _button_label(model_id),
                    callback_data=f"ms:m:{model_id}",
                )
                for model_id in chunk
            ]
        )
    return rows


# Telegram tolerates large keyboards, but Matrix renders every button as a
# numbered option and reacts to only the first 10. Keep pages within that limit
# there while showing more models at once on Telegram.
_BROWSER_PAGE_SIZE_TG = 8
_BROWSER_PAGE_SIZE_MX = 5
_SEARCH_PROMPT_TTL = 300.0
_SEARCH_QUERY_MAX_LEN = 120

PROVIDERS: tuple[str, ...] = (
    "claude",
    "codex",
    "gemini",
    "antigravity",
    "grok",
    "opencode",
    "omp",
    "pi",
)


@dataclass(frozen=True, slots=True)
class _ModelEntry:
    """One selectable model, with the text used to search it."""

    model_id: str
    label: str
    description: str = ""
    underlying: str = ""
    callback: str = ""


def _fit_button_label(label: str, *, limit: int = 60) -> str:
    """Clamp a label to Telegram's inline-button text limit."""
    return label if len(label) <= limit else f"{label[: limit - 1]}…"


def _page_size(key: SessionKey) -> int:
    """Number of model buttons per page for the transport in *key*."""
    return _BROWSER_PAGE_SIZE_MX if key.transport == "mx" else _BROWSER_PAGE_SIZE_TG


def _codex_cache(orch: Orchestrator) -> CodexModelCache | None:
    observer = orch._observers.codex_cache_obs
    return observer.get_cache() if observer else None


def _opencode_entries() -> list[_ModelEntry]:
    ordered = _opencode_selector_models()
    default_model = get_opencode_default_model()
    model_names = [model_id.split("/", 1)[-1] for model_id in ordered]
    duplicate_names = {name for name in model_names if model_names.count(name) > 1}

    def _label(model_id: str) -> str:
        provider, separator, model_name = model_id.partition("/")
        label = shorten_opencode_model_id(model_id) if separator else model_id
        if model_name in duplicate_names:
            label = f"{provider}: {model_name}" if separator else label
        if model_id == default_model:
            label = f"* {label}"
        return label

    return [
        _ModelEntry(
            model_id=model_id,
            label=_label(model_id),
            callback=f"ms:o:{index}:{_model_fingerprint(model_id)}",
        )
        for index, model_id in enumerate(ordered)
    ]


def _model_entries(  # noqa: C901, PLR0911
    orch: Orchestrator, provider: str
) -> list[_ModelEntry]:
    """Return the ordered, searchable model catalog for *provider*."""
    if provider == "claude":
        return [_ModelEntry(model_id=m, label=m.upper()) for m in CLAUDE_MODELS_ORDERED]
    if provider == "gemini":
        return [
            _ModelEntry(model_id=m, label=_button_label(m)) for m in _gemini_models_for_selector()
        ]
    if provider == "antigravity":
        return [
            _ModelEntry(
                model_id=name,
                label=name,
                callback=f"ms:a:{index}:{_model_fingerprint(name)}",
            )
            for index, name in enumerate(_antigravity_models_for_selector())
        ]
    if provider == "grok":
        return [_ModelEntry(model_id=m, label=m) for m in get_grok_models_ordered()]
    if provider == "opencode":
        return _opencode_entries()
    if provider == "omp":
        return [_ModelEntry(model_id=alias, label=alias) for alias in orch.config.omp_models]
    if provider == "pi":
        pi_entries: list[_ModelEntry] = []
        for model_id in _get_pi_models_ordered():
            parts = _split_prefixed_model_id(model_id, "pi/")
            if parts is None:
                label = model_id.removeprefix("pi/")
                pi_entries.append(_ModelEntry(model_id=model_id, label=label))
            else:
                provider_name, model_name = parts
                pi_entries.append(
                    _ModelEntry(
                        model_id=model_id,
                        label=model_name,
                        underlying=provider_name,
                    )
                )
        return pi_entries
    if provider == "codex":
        entries: list[_ModelEntry] = [
            _ModelEntry(model_id=alias, label=alias, underlying="local")
            for alias in orch.config.codex_local_models
        ]
        cache = _codex_cache(orch)
        models = cache.models if cache else []
        for model in models:
            parts = _split_prefixed_model_id(model.id, "codex/")
            entries.append(
                _ModelEntry(
                    model_id=model.id,
                    label=model.display_name or model.id,
                    description=model.description,
                    underlying=parts[0] if parts is not None else "",
                )
            )
        return entries
    return []


def _filter_entries(entries: list[_ModelEntry], query: str) -> list[_ModelEntry]:
    """Case-insensitive multi-token filter over id, label, and description."""
    tokens = [token for token in query.casefold().split() if token]
    if not tokens:
        return entries
    return [
        entry
        for entry in entries
        if all(
            token
            in f"{entry.underlying} {entry.model_id} {entry.label} {entry.description}".casefold()
            for token in tokens
        )
    ]


def _underlying_groups(entries: list[_ModelEntry]) -> list[tuple[str, int]]:
    """Return ``(underlying_provider, model_count)`` in catalog order."""
    counts: dict[str, int] = {}
    for entry in entries:
        if not entry.underlying:
            continue
        counts[entry.underlying] = counts.get(entry.underlying, 0) + 1
    return list(counts.items())


def _entry_label(entry: _ModelEntry, *, prefix_underlying: bool) -> str:
    if prefix_underlying and entry.underlying:
        return f"{entry.underlying}/{entry.label}"
    return entry.label


def _safe_query(query: str) -> str:
    """Keep user-entered filter text from breaking Markdown rendering."""
    return query.replace("`", "'").replace("\n", " ").strip()[:80]


def _select_prompt(provider: str) -> str:
    return t(f"model.select_{provider}")


def _page_count(total: int, size: int) -> int:
    return max(1, (total + size - 1) // size)


def _browser_text(  # noqa: PLR0913
    header: str,
    provider: str,
    *,
    query: str,
    total: int,
    page: int,
    pages: int,
    underlying: str = "",
) -> str:
    lines = [header, "", _select_prompt(provider)]
    if underlying:
        lines.append(t("model.underlying_line", underlying=underlying))
    if pages > 1:
        lines.append(t("model.page_indicator", page=page + 1, total=pages))
    if query:
        lines.append(t("model.filter_indicator", query=_safe_query(query), count=total))
    return "\n".join(lines)


def _no_models_text(header: str, provider: str, query: str) -> str:
    if query:
        return f"{header}\n\n{t('model.no_match', provider=provider.upper(), query=_safe_query(query))}"
    if provider == "codex":
        return f"{header}\n\n{t('model.no_codex')}"
    if provider == "gemini":
        return f"{header}\n\n{t('model.no_gemini')}"
    if provider == "opencode":
        return f"{header}\n\n{t('model.no_opencode')}"
    return f"{header}\n\n{t('model.no_models', provider=provider.upper())}"


def _browser_rows(  # noqa: PLR0913
    provider: str,
    entries: list[_ModelEntry],
    *,
    page: int,
    pages: int,
    query: str,
    underlying: str = "",
    prefix_underlying: bool = False,
    back_callback: str = "ms:b:root",
    columns: int = 2,
) -> list[list[Button]]:
    rows = _rows_of(
        [
            Button(
                text=_fit_button_label(_entry_label(entry, prefix_underlying=prefix_underlying)),
                callback_data=entry.callback or f"ms:m:{entry.model_id}",
            )
            for entry in entries
        ],
        per_row=columns,
    )

    if pages > 1:
        nav: list[Button] = []
        if page > 0:
            nav.append(Button(text=t("model.btn_prev"), callback_data=f"ms:g:{page - 1}"))
        if page < pages - 1:
            nav.append(Button(text=t("model.btn_next"), callback_data=f"ms:g:{page + 1}"))
        if nav:
            rows.append(nav)

    actions: list[Button] = []
    if query:
        clear_callback = f"ms:v:{provider}:{underlying}" if underlying else f"ms:p:{provider}"
        actions.append(Button(text=t("model.btn_clear"), callback_data=clear_callback))
    actions.append(Button(text=t("model.btn_search"), callback_data=f"ms:s:{provider}"))
    actions.append(Button(text=t("model.btn_back"), callback_data=back_callback))
    rows.append(actions)
    return rows


def _store_browser_state(  # noqa: PLR0913
    orch: Orchestrator,
    key: SessionKey,
    *,
    provider: str,
    query: str,
    page: int,
    underlying: str = "",
    awaiting_query: bool = False,
) -> None:
    orch._model_browser[key] = ModelBrowserState(
        provider=provider,
        query=query,
        page=page,
        underlying=underlying,
        awaiting_query=awaiting_query,
        updated_at=time.monotonic(),
    )


def clear_awaiting_model_search(orch: Orchestrator, key: SessionKey) -> None:
    """Stop treating the next message as a model-filter query."""
    state = orch._model_browser.get(key)
    if state is not None and state.awaiting_query:
        state.awaiting_query = False


async def consume_model_search(
    orch: Orchestrator,
    key: SessionKey,
    text: str,
) -> SelectorResponse | None:
    """Consume *text* as a model filter when the browser asked for one."""
    state = orch._model_browser.get(key)
    if state is None or not state.awaiting_query:
        return None
    if time.monotonic() - state.updated_at > _SEARCH_PROMPT_TTL:
        orch._model_browser.pop(key, None)
        return None

    query = text.strip()
    if not query or query.startswith(("/", "@")) or len(query) > _SEARCH_QUERY_MAX_LEN:
        clear_awaiting_model_search(orch, key)
        return None
    if query.casefold() in {"cancel", "abort"}:
        clear_awaiting_model_search(orch, key)
        return await _show_models(orch, key, state.provider, underlying=state.underlying)

    return await _show_models(
        orch,
        key,
        state.provider,
        query=query,
        underlying=state.underlying,
    )


async def show_provider_models(
    orch: Orchestrator,
    key: SessionKey,
    provider: str,
    *,
    query: str = "",
    page: int = 0,
) -> SelectorResponse:
    """Public entry point for ``/model <provider> [keyword]``."""
    if not query and page == 0:
        return await _open_backend(orch, key, provider)
    return await _show_models(orch, key, provider, query=query, page=page)


async def _open_backend(
    orch: Orchestrator,
    key: SessionKey,
    provider: str,
    *,
    query: str = "",
    page: int = 0,
) -> SelectorResponse:
    """Open a backend, inserting an underlying-provider step when needed."""
    if query or page:
        return await _show_models(orch, key, provider, query=query, page=page)

    entries = _model_entries(orch, provider)
    groups = _underlying_groups(entries)
    if len(groups) > 1:
        return await _underlying_step(orch, key, provider, entries=entries, groups=groups)
    return await _show_models(orch, key, provider)


async def _underlying_step(
    orch: Orchestrator,
    key: SessionKey,
    provider: str,
    *,
    entries: list[_ModelEntry] | None = None,
    groups: list[tuple[str, int]] | None = None,
) -> SelectorResponse:
    """Let the user pick the underlying provider for a multi-provider backend."""
    if entries is None:
        entries = _model_entries(orch, provider)
    if groups is None:
        groups = _underlying_groups(entries)
    if len(groups) <= 1:
        return await _show_models(orch, key, provider)

    _store_browser_state(orch, key, provider=provider, query="", page=0)

    buttons = [
        Button(
            text=_fit_button_label(f"{name} ({count})"),
            callback_data=f"ms:v:{provider}:{name}",
        )
        for name, count in groups
    ]
    rows = _rows_of(buttons)
    rows.append([Button(text=t("model.btn_all_models"), callback_data=f"ms:l:{provider}")])
    rows.append(
        [
            Button(text=t("model.btn_search"), callback_data=f"ms:s:{provider}"),
            Button(text=t("model.btn_back"), callback_data="ms:b:root"),
        ]
    )

    header = await _status_line(orch, key)
    text = f"{header}\n\n{t('model.pick_underlying', provider=provider.upper())}"
    return SelectorResponse(text=text, buttons=ButtonGrid(rows=rows))


async def _show_models(  # noqa: PLR0913
    orch: Orchestrator,
    key: SessionKey,
    provider: str,
    *,
    query: str = "",
    page: int = 0,
    underlying: str = "",
) -> SelectorResponse:
    """Render one page of a provider's (optionally filtered) model catalog."""
    all_entries = _model_entries(orch, provider)
    groups = _underlying_groups(all_entries)
    entries = all_entries
    if underlying:
        entries = [entry for entry in entries if entry.underlying == underlying]
    entries = _filter_entries(entries, query)
    prefix_underlying = len({entry.underlying for entry in entries if entry.underlying}) > 1
    back_callback = f"ms:u:{provider}" if underlying or len(groups) > 1 else "ms:b:root"

    size = _page_size(key)
    pages = _page_count(len(entries), size)
    page = max(0, min(page, pages - 1))
    _store_browser_state(
        orch,
        key,
        provider=provider,
        query=query,
        page=page,
        underlying=underlying,
    )

    header = await _status_line(orch, key)
    if not entries:
        rows = [[Button(text=t("model.btn_back"), callback_data=back_callback)]]
        if query:
            clear_callback = f"ms:v:{provider}:{underlying}" if underlying else f"ms:p:{provider}"
            rows.insert(0, [Button(text=t("model.btn_clear"), callback_data=clear_callback)])
        return SelectorResponse(
            text=_no_models_text(header, provider, query),
            buttons=ButtonGrid(rows=rows),
        )

    start = page * size
    rows = _browser_rows(
        provider,
        entries[start : start + size],
        page=page,
        pages=pages,
        query=query,
        underlying=underlying,
        prefix_underlying=prefix_underlying,
        back_callback=back_callback,
        columns=1 if provider == "antigravity" else 2,
    )
    text = _browser_text(
        header,
        provider,
        query=query,
        total=len(entries),
        page=page,
        pages=pages,
        underlying=underlying,
    )
    return SelectorResponse(text=text, buttons=ButtonGrid(rows=rows))


async def _search_prompt(orch: Orchestrator, key: SessionKey, provider: str) -> SelectorResponse:
    """Ask for a filter keyword and arm the next plain message as the query."""
    state = orch._model_browser.get(key)
    underlying = state.underlying if state is not None and state.provider == provider else ""
    _store_browser_state(
        orch,
        key,
        provider=provider,
        query="",
        page=0,
        underlying=underlying,
        awaiting_query=True,
    )
    header = await _status_line(orch, key)
    lines = [header, "", t("model.search_prompt", provider=provider.upper())]
    if underlying:
        lines.append(t("model.underlying_line", underlying=underlying))
    keyboard = ButtonGrid(rows=[[Button(text=t("model.btn_cancel"), callback_data="ms:c")]])
    return SelectorResponse(
        text="\n".join(lines),
        buttons=keyboard,
    )


def is_model_selector_callback(data: str) -> bool:
    """Return True if *data* belongs to the model selector wizard."""
    return data.startswith(MS_PREFIX)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def model_selector_start(  # noqa: C901
    orch: Orchestrator,
    key: SessionKey,
) -> SelectorResponse:
    """Build the initial ``/model`` response with provider buttons.

    Returns a ``SelectorResponse``. Buttons are ``None`` when no providers
    are authenticated.
    """
    auth = await asyncio.to_thread(check_all_auth, orch.config.claude_account_dir)
    authed = [
        name for name, result in auth.items() if provider_available(orch.config, name, result)
    ]

    header = await _status_line(orch, key)

    if not authed:
        return SelectorResponse(
            text=f"{header}\n\n{t('model.no_auth')}",
        )

    if len(authed) == 1:
        return await _open_backend(orch, key, authed[0])

    buttons: list[Button] = []
    if "claude" in authed:
        buttons.append(Button(text="CLAUDE", callback_data="ms:p:claude"))
    if "codex" in authed:
        buttons.append(Button(text="CODEX", callback_data="ms:p:codex"))
    if "gemini" in authed:
        buttons.append(Button(text="GEMINI", callback_data="ms:p:gemini"))
    if "antigravity" in authed:
        buttons.append(Button(text="ANTIGRAVITY", callback_data="ms:p:antigravity"))
    if "grok" in authed:
        buttons.append(Button(text="GROK BUILD", callback_data="ms:p:grok"))
    if "opencode" in authed:
        buttons.append(Button(text="OPENCODE", callback_data="ms:p:opencode"))
    if "omp" in authed:
        buttons.append(Button(text="OH MY PI", callback_data="ms:p:omp"))
    if "pi" in authed:
        buttons.append(Button(text="PI", callback_data="ms:p:pi"))

    provider_rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    keyboard = ButtonGrid(rows=provider_rows)
    return SelectorResponse(text=f"{header}\n\n{t('model.pick_provider')}", buttons=keyboard)


async def effort_selector_start(
    orch: Orchestrator,
    key: SessionKey,
) -> SelectorResponse:
    """Build the ``/effort`` response: effort buttons for the active provider.

    ``/effort`` always targets the **current active session** (main DM or topic):
    it changes only that session's reasoning effort and never the configured
    default. The buttons use a dedicated ``ms:e:<effort>`` callback so they route
    to the per-session apply path, distinct from the ``/model`` wizard's
    ``ms:r`` step (which sets the global default for the main chat). Providers
    without reasoning effort (Gemini and OpenCode) return an info message only.
    """
    # Effort range is scoped to the active session's model (main DM session has
    # its own model/effort, like a topic). Fall back to the config default model
    # only when no active session exists yet.
    session = await orch._sessions.get_active(key)
    if session:
        model, provider = session.model, session.provider
    else:
        model, provider = orch.resolve_runtime_target(orch._config.model)

    supported = _supported_efforts(orch, model)
    if not supported:
        return SelectorResponse(text=t("effort.unsupported", provider=provider))

    buttons = [Button(text=_EFFORT_LABELS.get(e, e), callback_data=f"ms:e:{e}") for e in supported]
    keyboard = ButtonGrid(
        rows=[
            *_rows_of(buttons),
            [Button(text=t("model.btn_back"), callback_data="ms:b:root")],
        ]
    )
    header = await _status_line(orch, key)
    return SelectorResponse(text=f"{header}\n\n{t('effort.select', model=model)}", buttons=keyboard)


async def handle_model_callback(  # noqa: C901, PLR0911, PLR0912
    orch: Orchestrator,
    key: SessionKey,
    data: str,
) -> SelectorResponse:
    """Route an ``ms:*`` callback to the correct wizard step.

    Returns a ``SelectorResponse`` for editing the message in-place.
    """
    logger.debug("Model selector step=%s", data[:40])
    parts = data[len(MS_PREFIX) :].split(":", 2)
    action = parts[0] if parts else ""
    payload = parts[1] if len(parts) > 1 else ""
    extra = parts[2] if len(parts) > 2 else ""

    if action == "b" and payload == "root":
        return await model_selector_start(orch, key)
    if action == "p":
        if payload not in PROVIDERS:
            return await model_selector_start(orch, key)
        return await _open_backend(orch, key, payload)
    if action == "u":
        if payload not in PROVIDERS:
            return await model_selector_start(orch, key)
        return await _underlying_step(orch, key, payload)
    if action == "v":
        if payload not in PROVIDERS:
            return await model_selector_start(orch, key)
        return await _show_models(orch, key, payload, underlying=extra)
    if action == "l":
        if payload not in PROVIDERS:
            return await model_selector_start(orch, key)
        return await _show_models(orch, key, payload)
    if action == "g":
        state = orch._model_browser.get(key)
        if state is None:
            return await model_selector_start(orch, key)
        page = int(payload) if payload.isdigit() else 0
        return await _show_models(
            orch,
            key,
            state.provider,
            query=state.query,
            page=page,
            underlying=state.underlying,
        )
    if action == "s":
        state = orch._model_browser.get(key)
        provider = payload or (state.provider if state else "")
        if provider not in PROVIDERS:
            return await model_selector_start(orch, key)
        return await _search_prompt(orch, key, provider)
    if action == "c":
        orch._model_browser.pop(key, None)
        return await model_selector_start(orch, key)
    if action == "b":
        state = orch._model_browser.get(key)
        if state is not None and state.provider == payload:
            return await _show_models(
                orch,
                key,
                payload,
                query=state.query,
                page=state.page,
                underlying=state.underlying,
            )
        return await _open_backend(orch, key, payload)

    if action == "m":
        return await _handle_model_selected(orch, key, payload)

    if action in ("o", "a"):
        models = (
            _opencode_selector_models() if action == "o" else _antigravity_models_for_selector()
        )
        try:
            model_id = models[int(payload)]
        except (ValueError, IndexError):
            logger.warning("Invalid model selection")
            return SelectorResponse(text=t("model.unknown_action"))
        if not payload.isdecimal() or extra != _model_fingerprint(model_id):
            logger.warning("Stale model selection")
            return SelectorResponse(text=t("model.unknown_action"))
        return await _handle_model_selected(orch, key, model_id)

    if action == "r":
        return await _handle_reasoning_selected(orch, key, effort=payload, model_id=extra)

    if action == "e":
        return await _handle_effort_selected(orch, key, effort=payload)

    logger.warning("Unknown model selector callback: %s", data)
    return SelectorResponse(text=t("model.unknown_action"))


@dataclass(frozen=True)
class _SwitchContext:
    model_id: str
    new_provider: str
    is_topic: bool
    same_model: bool
    provider_changed: bool
    reasoning_effort: str | None


async def _persist_switch_target(
    orch: Orchestrator,
    key: SessionKey,
    active_session: SessionData | None,
    ctx: _SwitchContext,
) -> tuple[str, int]:
    """Persist the new target onto the next-message session; return resume state.

    Kills in-flight processes, writes the picked provider/model/effort onto the
    session the next message resolves, and returns that session's target-provider
    ``(session_id, message_count)`` for the resume hint.

    Reasoning effort is per-session (like model): a topic change touches only
    that topic's session; a main/DM change updates the global default (handled
    by the caller). On a provider switch, re-validate the carried-over effort
    against the new provider and reset to a safe default when it is unsupported
    (e.g. Claude ``max`` -> Codex) so an invalid value never reaches the CLI.
    """
    current_effort = (
        active_session.reasoning_effort
        if active_session and active_session.reasoning_effort
        else orch._config.reasoning_effort
    )
    effort = ctx.reasoning_effort
    if (
        effort is None
        and ctx.provider_changed
        and _validate_reasoning_effort(orch, ctx.model_id, current_effort) is not None
    ):
        effort = "medium"

    resume_source: SessionData | None = active_session
    if not ctx.same_model:
        await orch._process_registry.kill_by_chat_topic(key.chat_id, key.topic_id)
        if ctx.is_topic:
            # A topic never updates global config, so persist the picked target
            # onto the session the next message will actually resolve.
            # resolve_session_target creates it when missing and retargets or
            # replaces it when stale, so the chosen model+effort survive instead
            # of falling back to config on the next turn.
            resolved, created = await orch._sessions.resolve_session_target(
                key,
                provider=ctx.new_provider,
                model=ctx.model_id,
                reasoning_effort=effort,
            )
            resume_source = None if created else resolved
        elif active_session is not None:
            await orch._sessions.sync_session_target(
                active_session,
                provider=ctx.new_provider,
                model=ctx.model_id,
                reasoning_effort=effort,
            )
    elif ctx.is_topic and effort is not None:
        # effort-only change inside a topic: persist to the topic session only.
        if active_session is not None:
            await orch._sessions.sync_session_target(active_session, reasoning_effort=effort)
        else:
            await orch._sessions.resolve_session_target(
                key,
                provider=ctx.new_provider,
                model=ctx.model_id,
                reasoning_effort=effort,
            )

    return _resume_state_for_provider(resume_source, ctx.new_provider)


async def switch_model(
    orch: Orchestrator,
    key: SessionKey,
    model_id: str,
    *,
    reasoning_effort: str | None = None,
) -> str:
    """Execute model switch: kill topic processes, preserve sessions, persist config.

    Shared by ``/model <name>`` text command and the wizard callbacks.
    """
    if orch.models.provider_for(model_id) == "omp" and model_id not in orch.config.omp_models:
        return t("model.unknown_action")
    is_topic = key.topic_id is not None
    active_session = await orch._sessions.get_active(key)

    # Compare against the active session's model when one exists (main DM or
    # topic). This keeps /model re-aligning a session whose model has diverged
    # from config.model (e.g. session opus, config gpt-5.5 -> /model gpt-5.5
    # still syncs the session), while the `if not is_topic:` block below keeps
    # updating the global default only from the main chat.
    old = active_session.model if active_session else orch._config.model
    same_model = old == model_id
    effort_only = same_model and reasoning_effort is not None

    # In a topic, same_model alone is a no-op. In the main chat a /model also
    # re-aligns the global default, so only short-circuit when config.model
    # already matches too (otherwise fall through to update it below).
    if same_model and reasoning_effort is None and (is_topic or orch._config.model == model_id):
        return t("model.already_running", model=model_id)

    old_provider = orch.models.provider_for(old)
    new_provider = orch.models.provider_for(model_id)
    provider_changed = old_provider != new_provider

    validation_error = _validate_reasoning_effort(orch, model_id, reasoning_effort)
    if validation_error is not None:
        return validation_error

    orch._model_browser.pop(key, None)

    resume_session_id, resume_message_count = await _persist_switch_target(
        orch,
        key,
        active_session,
        _SwitchContext(
            model_id=model_id,
            new_provider=new_provider,
            is_topic=is_topic,
            same_model=same_model,
            provider_changed=provider_changed,
            reasoning_effort=reasoning_effort,
        ),
    )

    if not is_topic:
        # Global config: update only from main chat / DM (not from topics).
        orch._config.model = model_id
        orch._cli_service.update_default_model(model_id)
        # Always realign provider to the new model's provider so config.model
        # and config.provider stay consistent. provider_changed is session-based
        # (used for session effort re-validation above) and can be False here
        # even when config.provider is stale (config had diverged from session).
        orch._config.provider = new_provider

        updates: dict[str, object] = {"model": model_id, "provider": new_provider}
        # Keep config.reasoning_effort consistent with the new config.model. Use
        # the explicit effort (e.g. /model wizard reasoning step), NOT the
        # session-mutated ``effort`` whose medium reset is for the session only.
        # Without an explicit value, re-validate the existing default against
        # model_id and reset to medium only when it is unsupported (e.g. config
        # carried Claude ``max`` while switching the default to Codex).
        if reasoning_effort is not None:
            orch._config.reasoning_effort = reasoning_effort
            orch._cli_service.update_reasoning_effort(reasoning_effort)
            updates["reasoning_effort"] = reasoning_effort
        elif _validate_reasoning_effort(orch, model_id, orch._config.reasoning_effort) is not None:
            orch._config.reasoning_effort = "medium"
            orch._cli_service.update_reasoning_effort("medium")
            updates["reasoning_effort"] = "medium"

        await update_config_file_async(orch.paths.config_path, **updates)

        # Sub-agent: also sync model/provider/effort to agents.json so the
        # registry stays current and survives restarts without merge hacks.
        if orch.paths.ductor_home.parent.name == "agents":
            agents_path = orch.paths.ductor_home.parent.parent / "agents.json"
            agent_name = orch._cli_service._config.agent_name
            registry_updates = dict(updates)
            # Codex and Claude both use reasoning_effort — only drop it when
            # switching to a provider that has no notion of effort.
            if (
                new_provider not in {"codex", "claude", "grok", "pi"}
                and "reasoning_effort" not in registry_updates
            ):
                registry_updates["reasoning_effort"] = None
            await asyncio.to_thread(
                update_agent_fields, agents_path, agent_name, **registry_updates
            )

    is_busy = orch.is_chat_busy(key.chat_id, key.topic_id)
    logger.info("Model switch model=%s provider=%s", model_id, orch._config.provider)

    summary = _build_switch_summary(
        _SwitchSummaryContext(
            old_model=old,
            new_model=model_id,
            old_provider=old_provider,
            new_provider=new_provider,
            provider_changed=provider_changed,
            reasoning_effort=reasoning_effort,
            effort_only=effort_only,
            resume_session_id=resume_session_id,
            resume_message_count=resume_message_count,
        )
    )
    if is_busy:
        summary += f"\n\n_{t('model.switched_while_busy')}_"
    return summary


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _status_line(orch: Orchestrator, key: SessionKey) -> str:
    """Current model + reasoning effort as a short header."""
    session = await orch._sessions.get_active(key)
    if session:
        model = session.model
        provider = session.provider
        # Effective (session-first) effort, matching /status and the runtime.
        effort = session.reasoning_effort or orch._config.reasoning_effort
    else:
        model, provider = orch.resolve_runtime_target(orch._config.model)
        effort = orch._config.reasoning_effort

    if (provider == "codex" or provider in STATIC_EFFORTS) and effort and effort != "default":
        current = (
            f"{t('model.header')}\n{t('model.current_with_effort', model=model, effort=effort)}"
        )
    else:
        current = f"{t('model.header')}\n{t('model.current', model=model)}"

    if key.topic_id is None:
        configured = orch._config.model
        if model != configured:
            current += f"\n{t('model.configured_default', configured=configured)}"

    return current


async def _build_model_step(
    provider: str,
    header: str,
    codex_cache: CodexModelCache | None = None,
    local_models: tuple[str, ...] = (),
    omp_models: tuple[str, ...] = (),
) -> SelectorResponse:
    """Build the model selection keyboard for a provider."""
    if provider in ("claude", "grok", "omp"):
        if provider == "claude":
            buttons = [
                Button(text=m.upper(), callback_data=f"ms:m:{m}") for m in CLAUDE_MODELS_ORDERED
            ]
            prompt = t("model.select_claude")
        elif provider == "omp":
            buttons = [Button(text=m, callback_data=f"ms:m:{m}") for m in omp_models]
            prompt = t("model.select_omp")
        else:
            buttons = [Button(text=m, callback_data=f"ms:m:{m}") for m in get_grok_models_ordered()]
            prompt = t("model.select_grok")
        keyboard = ButtonGrid(
            rows=[
                *_rows_of(buttons),
                [Button(text=t("model.btn_back"), callback_data="ms:b:root")],
            ]
        )
        return SelectorResponse(text=f"{header}\n\n{prompt}", buttons=keyboard)

    if provider == "gemini":
        gemini_models = _gemini_models_for_selector()
        if not gemini_models:
            keyboard = ButtonGrid(
                rows=[
                    [Button(text=t("model.btn_back"), callback_data="ms:b:root")],
                ]
            )
            return SelectorResponse(
                text=f"{header}\n\n{t('model.no_gemini')}",
                buttons=keyboard,
            )

        gemini_rows = _chunk_buttons(gemini_models)
        gemini_rows.append([Button(text=t("model.btn_back"), callback_data="ms:b:root")])
        keyboard = ButtonGrid(rows=gemini_rows)
        return SelectorResponse(text=f"{header}\n\n{t('model.select_gemini')}", buttons=keyboard)

    if provider == "antigravity":
        antigravity_rows = [
            [Button(text=name, callback_data=f"ms:a:{index}:{_model_fingerprint(name)}")]
            for index, name in enumerate(_antigravity_models_for_selector())
        ]
        antigravity_rows.append([Button(text=t("model.btn_back"), callback_data="ms:b:root")])
        keyboard = ButtonGrid(rows=antigravity_rows)
        return SelectorResponse(
            text=f"{header}\n\n{t('model.select_antigravity')}", buttons=keyboard
        )

    if provider == "opencode":
        return _build_opencode_step(header)

    return _build_codex_step(header, codex_cache, local_models)


def _build_opencode_step(header: str) -> SelectorResponse:
    """Build the model selection keyboard for opencode.

    Shows the user's default opencode model first (labeled), then recently
    used models, then the rest of the discovered list — deduplicated and
    capped so the keyboard stays manageable.
    """
    ordered = _opencode_selector_models()
    if not ordered:
        keyboard = ButtonGrid(
            rows=[
                [Button(text=t("model.btn_back"), callback_data="ms:b:root")],
            ]
        )
        return SelectorResponse(
            text=f"{header}\n\n{t('model.no_opencode')}",
            buttons=keyboard,
        )
    default_model = get_opencode_default_model()
    model_names = [model_id.split("/", 1)[-1] for model_id in ordered]
    duplicate_names = {name for name in model_names if model_names.count(name) > 1}

    def _label(model_id: str) -> str:
        provider, separator, model_name = model_id.partition("/")
        label = shorten_opencode_model_id(model_id) if separator else model_id
        if model_name in duplicate_names:
            label = f"{provider}: {model_name}" if separator else label
        if model_id == default_model:
            label = f"* {label}"
        return label if len(label) <= 64 else f"{label[:63]}…"

    opencode_buttons = [
        Button(
            text=_label(model_id),
            callback_data=f"ms:o:{index}:{_model_fingerprint(model_id)}",
        )
        for index, model_id in enumerate(ordered)
    ]
    opencode_rows = _rows_of(opencode_buttons)
    opencode_rows.append([Button(text=t("model.btn_back"), callback_data="ms:b:root")])
    keyboard = ButtonGrid(rows=opencode_rows)
    return SelectorResponse(text=f"{header}\n\n{t('model.select_opencode')}", buttons=keyboard)


_OPENCODE_SELECTOR_CAP = 20


def _model_fingerprint(model_id: str) -> str:
    """Return a compact token that prevents stale index callbacks selecting another model."""
    return hashlib.sha256(model_id.encode()).hexdigest()[:8]


def _opencode_selector_models() -> list[str]:
    """Order selector models: default, then recent, then discovered, deduped."""
    default_model = get_opencode_default_model()
    recent = get_opencode_recent_models()
    discovered = list(get_opencode_models_ordered())
    seen: set[str] = set()
    ordered: list[str] = []
    for model_id in (default_model, *recent, *discovered):
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        ordered.append(model_id)
        if len(ordered) >= _OPENCODE_SELECTOR_CAP:
            break
    return ordered


def _build_codex_step(
    header: str, codex_cache: CodexModelCache | None, local_models: tuple[str, ...]
) -> SelectorResponse:
    """Build the model selection keyboard for Codex from the live cache."""
    # Use cache instead of live discovery
    codex_models = codex_cache.models if codex_cache else []
    if not codex_models and not local_models:
        keyboard = ButtonGrid(
            rows=[
                [Button(text=t("model.btn_back"), callback_data="ms:b:root")],
            ]
        )
        return SelectorResponse(text=f"{header}\n\n{t('model.no_codex')}", buttons=keyboard)

    rows: list[list[Button]] = [
        [Button(text=alias, callback_data=f"ms:m:{alias}")] for alias in local_models
    ]
    rows.extend([Button(text=m.display_name, callback_data=f"ms:m:{m.id}")] for m in codex_models)
    rows.append([Button(text=t("model.btn_back"), callback_data="ms:b:root")])

    keyboard = ButtonGrid(rows=rows)
    return SelectorResponse(text=f"{header}\n\n{t('model.select_codex')}", buttons=keyboard)


async def _handle_model_selected(
    orch: Orchestrator,
    key: SessionKey,
    model_id: str,
) -> SelectorResponse:
    """Handle a model button press.

    Codex and Claude show a reasoning sub-selector; other providers switch
    directly.
    """
    if model_id.startswith("local-") and model_id not in orch.config.codex_local_models:
        return SelectorResponse(text=t("model.unknown_action"))
    provider = orch.models.provider_for(model_id)

    if provider in ("gemini", "antigravity"):
        result = await switch_model(orch, key, model_id)
        return SelectorResponse(text=result)

    efforts = _supported_efforts(orch, model_id)
    if not efforts:
        result = await switch_model(orch, key, model_id)
        return SelectorResponse(text=result)

    buttons = [
        Button(
            text=_EFFORT_LABELS.get(e, e),
            callback_data=f"ms:r:{e}:{model_id}",
        )
        for e in efforts
    ]
    keyboard = ButtonGrid(
        rows=[
            *_rows_of(buttons),
            [Button(text=t("model.btn_back"), callback_data=f"ms:b:{provider}")],
        ]
    )

    header = await _status_line(orch, key)
    return SelectorResponse(
        text=f"{header}\n\n{t('model.thinking_level', model=model_id)}", buttons=keyboard
    )


async def _handle_reasoning_selected(
    orch: Orchestrator,
    key: SessionKey,
    *,
    effort: str,
    model_id: str,
) -> SelectorResponse:
    """Handle a reasoning effort button press. Final step: switch model + effort."""
    result = await switch_model(orch, key, model_id, reasoning_effort=effort)
    return SelectorResponse(text=result)


def _kill_interactive_repl(orch: Orchestrator, key: SessionKey) -> None:
    """Drop a pooled interactive REPL so it respawns with the new effort.

    Guarded: this base may predate interactive REPLs (#156), where
    ``cli_service`` has no ``kill_interactive_repl`` -- then this is a no-op.
    """
    repl_kill = getattr(orch._cli_service, "kill_interactive_repl", None)
    if repl_kill is not None:
        repl_kill(key.transport, key.chat_id, key.topic_id)


async def _handle_effort_selected(
    orch: Orchestrator,
    key: SessionKey,
    *,
    effort: str,
) -> SelectorResponse:
    """Apply a ``/effort`` selection to the active session only.

    Unlike the ``/model`` wizard, ``/effort`` is per-session: it sets the
    current session's reasoning effort (validated against the session's model,
    reset to ``medium`` when unsupported) and never changes the configured
    default model or effort.
    """
    session = await orch._sessions.get_active(key)
    if session is None:
        # No active session yet: create one scoped to the configured default
        # model and record the chosen effort on it. This stays per-session and
        # never mutates the configured default (no update_default_model /
        # update_reasoning_effort, no orch._config writes).
        model, _ = orch.resolve_runtime_target(orch._config.model)
        if _validate_reasoning_effort(orch, model, effort) is not None:
            effort = "medium"
        await orch._sessions.resolve_session(key, model=model, reasoning_effort=effort)
        _kill_interactive_repl(orch, key)
        return SelectorResponse(text=t("model.effort_updated", effort=effort))

    if _validate_reasoning_effort(orch, session.model, effort) is not None:
        effort = "medium"
    await orch._sessions.sync_session_target(session, reasoning_effort=effort)
    _kill_interactive_repl(orch, key)
    return SelectorResponse(text=t("model.effort_updated", effort=effort))
