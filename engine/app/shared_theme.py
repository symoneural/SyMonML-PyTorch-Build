"""Engine-app portfolio metadata and `/api/apps/theme.css` adapter using canonical `shared.design` tokens."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_STACK_ROOT = str(Path(__file__).resolve().parents[2])
if _STACK_ROOT not in sys.path:
    sys.path.insert(0, _STACK_ROOT)

from shared.design import load_app_theme_tokens  # noqa: E402

SYMON_DESIGN_TOKENS: dict[str, str] = load_app_theme_tokens()

PORTFOLIO_SURFACES: dict[str, dict[str, Any]] = {
    "ravencalc": {
        "category": "mathematics",
        "api_prefix": "/api/ravencalc",
        "native_clients": ["Symoneural (iOS)", "RavenCalc (SwiftUI)"],
        "theme_endpoint": "/api/apps/theme.css",
    },
    "sigils": {
        "category": "creative",
        "api_prefix": "/api/sigils",
        "native_clients": ["Web Portal", "SyMoNeuRaL (iOS)"],
        "theme_endpoint": "/api/apps/theme.css",
    },
    "streamer": {
        "category": "media",
        "api_prefix": "/api/streamer",
        "native_clients": ["SymonTV (Android TV)", "SymoNeuralTVRestream (Swift)"],
        "theme_endpoint": "/api/apps/theme.css",
    },
    "voice": {
        "category": "speech",
        "api_prefix": "/api/voice",
        "native_clients": ["CPU ASR/TTS Pipeline"],
        "theme_endpoint": "/api/apps/theme.css",
    },
    "live": {
        "category": "broadcast",
        "api_prefix": "/api/live",
        "native_clients": ["OBS WebSocket Rack", "SymonControl (iOS)"],
        "theme_endpoint": "/api/apps/theme.css",
    },
    "remix": {
        "category": "music",
        "api_prefix": "/api/remix",
        "native_clients": ["Standalone HTML (/api/remix)", "SYMON_REMIX_ENABLED=1 gate"],
        "theme_endpoint": "/api/apps/theme.css",
    },
}


def render_shared_theme_css() -> str:
    """Return canonical warm-charcoal editorial CSS tokens sourced from `portal/design/symon-design-tokens.json`."""
    t = load_app_theme_tokens()
    return "\n".join(
        [
            ":root {",
            "  color-scheme: dark;",
            f"  --symon-bg: {t['bg']};",
            f"  --symon-surface: {t['surface']};",
            f"  --symon-surface-elevated: {t['surface_elevated']};",
            f"  --symon-border: {t['border']};",
            f"  --symon-fg: {t['fg']};",
            f"  --symon-fg-secondary: {t['fg_secondary']};",
            f"  --symon-green: {t['green']};",
            f"  --symon-amber: {t['amber']};",
            f"  --symon-danger: {t['danger']};",
            '  --symon-font-sans: "Inter", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;',
            '  --symon-font-mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;',
            "}",
            "html, body {",
            "  margin: 0;",
            "  background: var(--symon-bg);",
            "  color: var(--symon-fg);",
            "  font: 15px/1.6 var(--symon-font-sans);",
            "}",
            ".symon-surface {",
            "  background: var(--symon-surface);",
            "  border: 1px solid var(--symon-border);",
            "  border-radius: 12px;",
            "}",
            ".symon-accent { color: var(--symon-green); }",
            ".symon-warn { color: var(--symon-amber); }",
            "",
        ]
    )
