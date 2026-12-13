"""Single-source SyMoNeuRaL design token reader (`portal/design/symon-design-tokens.json`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[2]
THEME_TOKENS_PATH = STACK_ROOT / "portal" / "design" / "symon-design-tokens.json"

_FALLBACK_COLORS: dict[str, str] = {
    "bg": "#171715",
    "surface": "#1e1e1c",
    "surface_elevated": "#22221f",
    "border": "#2e2e2a",
    "fg": "#eceae4",
    "fg_secondary": "#a8a69e",
    "green": "#2dbe60",
    "amber": "#e5a03c",
    "danger": "#e06060",
}


def load_design_tokens(path: Path | None = None) -> dict[str, Any]:
    """Load the full design token JSON specification from `portal/design/symon-design-tokens.json`."""
    target = path or THEME_TOKENS_PATH
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_app_theme_tokens(path: Path | None = None) -> dict[str, str]:
    """Map canonical design tokens into lowercase CSS variables used by `/api/apps/theme.css`."""
    spec = load_design_tokens(path)
    color = spec.get("color") if isinstance(spec.get("color"), dict) else {}

    def _pick(key: str, default_key: str) -> str:
        raw = str(color.get(key) or _FALLBACK_COLORS[default_key]).strip()
        return raw.lower() if raw.startswith("#") else raw

    return {
        "bg": _pick("canvas", "bg"),
        "surface": _pick("surfacePrimary", "surface"),
        "surface_elevated": _pick("surfaceElevated", "surface_elevated"),
        "border": _FALLBACK_COLORS["border"],
        "fg": _pick("textPrimary", "fg"),
        "fg_secondary": _pick("textSecondary", "fg_secondary"),
        "green": _pick("accentEmerald", "green"),
        "amber": _pick("accentAmber", "amber"),
        "danger": _pick("accentRed", "danger"),
    }
