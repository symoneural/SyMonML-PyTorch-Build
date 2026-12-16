"""Unified first-party domain app status registry for SymonStack (`engine/app/`).

Domain packages under `engine/app/` stay framework-free (no FastAPI/HTTP coupling);
HTTP FastAPI routers are mounted centrally in `engine/api/routes/apps.py`.
Standalone-packaged `engine/app/remix/` retains its independent package boundary.
"""
from __future__ import annotations

from typing import Any

from . import live, mining, ravencalc, remix, sigils, streamer, symonbuild, voice
from .shared_theme import PORTFOLIO_SURFACES, SYMON_DESIGN_TOKENS, render_shared_theme_css


def apps_status() -> dict[str, Any]:
    """Live per-app readiness and configuration status for all engine/app modules."""
    units = [
        ravencalc.status(),
        sigils.status(),
        streamer.status(),
        voice.status(),
        live.status(),
        remix.status(),
    ]
    return {
        "schema": 1,
        "count": len(units),
        "theme": {
            "endpoint": "/api/apps/theme.css",
            "tokens": dict(SYMON_DESIGN_TOKENS),
        },
        "portfolio": dict(PORTFOLIO_SURFACES),
        "apps": {u.get("id", f"app_{idx}"): u for idx, u in enumerate(units)},
        "units": units,
    }


__all__ = [
    "PORTFOLIO_SURFACES",
    "SYMON_DESIGN_TOKENS",
    "apps_status",
    "live",
    "mining",
    "ravencalc",
    "remix",
    "render_shared_theme_css",
    "sigils",
    "streamer",
    "symonbuild",
    "voice",
]
