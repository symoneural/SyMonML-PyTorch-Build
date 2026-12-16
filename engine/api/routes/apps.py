"""Centralized mounting of first-party app HTTP routers and theme catalog."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response

from engine.app import remix
from engine.app.shared_theme import render_shared_theme_css

from . import live, mining, ravencalc, sigils, streamer, streamer_guide, symonbuild, voice


def build_router(rt: Any) -> APIRouter:
    """Mount `/api/apps*` catalog routes plus all first-party domain app HTTP routers."""
    router = APIRouter()

    @router.get("/api/apps", tags=["apps"])
    def list_engine_apps() -> dict[str, Any]:
        return {"ok": True, **rt.apps_status()}

    @router.get("/api/apps/theme.css", tags=["apps"])
    def get_apps_theme_css() -> Response:
        return Response(content=render_shared_theme_css(), media_type="text/css; charset=utf-8")

    router.include_router(ravencalc.build_router(rt), prefix="/api/ravencalc")
    router.include_router(sigils.router, prefix="/api/sigils")
    router.include_router(streamer.router, prefix="/api/streamer")
    router.include_router(streamer_guide.router, prefix="/api/streamer/guide")
    router.include_router(voice.router, prefix="/api/voice")
    router.include_router(live.router, prefix="/api/live")
    router.include_router(mining.router, prefix="/api/mining")
    router.include_router(symonbuild.build_router(rt), prefix="/api/symonbuild")
    # Preserve independent standalone-packaged GPL-held DJ remix package boundary
    router.include_router(remix.router, prefix="/api/remix")
    return router
