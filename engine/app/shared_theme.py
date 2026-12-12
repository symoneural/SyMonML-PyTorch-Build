"""Shared SyMoNeuRaL design-system tokens and portfolio metadata for engine apps."""
from __future__ import annotations

from typing import Any

SYMON_DESIGN_TOKENS: dict[str, str] = {
    "bg": "#171715",
    "surface": "#1e1e1c",
    "surface_elevated": "#262623",
    "border": "#2e2e2a",
    "fg": "#eceae4",
    "fg_secondary": "#a8a49b",
    "green": "#2dbe60",
    "amber": "#e5a03c",
    "danger": "#d9534f",
}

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
    """Return canonical warm-charcoal editorial CSS tokens aligned with the SyMoNeuRaL portal."""
    t = SYMON_DESIGN_TOKENS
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
