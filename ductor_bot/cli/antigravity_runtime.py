"""Shared host runtime helpers for the Antigravity CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def configured_antigravity_models(home: Path | None = None) -> tuple[str, ...]:
    """Return the model selected in the official Antigravity settings."""
    root = home or Path.home()
    settings = root / ".gemini" / "antigravity-cli" / "settings.json"
    data = _read_json(settings)
    model = data.get("model")
    if not isinstance(model, str) or not model.strip():
        return ()
    return (model.strip(),)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}
