"""Unified FastAPI app-module registry for SymonStack (`engine/app/`).

Mounts first-party salvaged subsystems cleanly inside `engine/api/app.py` without
breaking 3-zone isolation (`engine/` never imports `bridges/` or `portal/`).
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.responses import Response

from . import live, mining, ravencalc, remix, sigils, streamer, voice
from .shared_theme import PORTFOLIO_SURFACES, SYMON_DESIGN_TOKENS, render_shared_theme_css

apps_router = APIRouter(tags=["apps"])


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


@apps_router.get("/api/apps")
def list_engine_apps() -> dict[str, Any]:
    return {"ok": True, **apps_status()}


@apps_router.get("/api/apps/theme.css")
def get_apps_theme_css() -> Response:
    return Response(content=render_shared_theme_css(), media_type="text/css; charset=utf-8")


def register_app_routers(app: FastAPI) -> None:
    """Include all salvaged engine/app HTTP routers onto the main FastAPI instance."""
    app.include_router(apps_router)
    app.include_router(ravencalc.router, prefix="/api/ravencalc")
    app.include_router(sigils.router, prefix="/api/sigils")
    app.include_router(streamer.router, prefix="/api/streamer")
    app.include_router(streamer.guide_router, prefix="/api/streamer/guide")
    app.include_router(voice.router, prefix="/api/voice", tags=["voice"])
    app.include_router(live.router, prefix="/api/live", tags=["live"])
    app.include_router(remix.router, prefix="/api/remix", tags=["remix"])
    app.include_router(mining.router, prefix="/api/mining", tags=["mining"])


__all__ = [
    "apps_router",
    "apps_status",
    "live",
    "mining",
    "ravencalc",
    "register_app_routers",
    "remix",
    "sigils",
    "streamer",
    "voice",
]
