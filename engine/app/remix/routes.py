"""HTTP router for Symon Remix (`engine/app/remix`) inside SymonStack."""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .symoneural_dj.config import load_settings
from .symoneural_dj.cover import render_cover
from .symoneural_dj.symon_client import PlaylistGenerationError, parse_tracklist

router = APIRouter(tags=["remix"])


class ParseTracklistBody(BaseModel):
    raw_reply: str = Field(..., min_length=1, max_length=65536)


def license_cleared() -> bool:
    """True only when explicit operator opt-in is set pending SPDX cleanup confirmation."""
    return os.environ.get("SYMON_REMIX_ENABLED", "0").strip() == "1"


def status() -> dict[str, Any]:
    settings = load_settings()
    spotify_ready = bool(settings.spotify_client_id and settings.spotify_client_secret)
    if not license_cleared():
        return {
            "id": "remix",
            "name": "Symon Remix (symoneural_dj)",
            "ready": False,
            "state": "pending_license_confirmation",
            "detail": (
                "Held behind SYMON_REMIX_ENABLED=1: placement-triage flagged 7 files in "
                "symoneural_dj/ carrying GPL-2.0-or-later SPDX tags conflicting with docs/LICENSING.md."
            ),
            "spotify_configured": spotify_ready,
            "prefix": "/api/remix",
        }
    return {
        "id": "remix",
        "name": "Symon Remix (symoneural_dj)",
        "ready": True,
        "state": "ready" if spotify_ready else "not_configured",
        "spotify_configured": spotify_ready,
        "symon_url": settings.symon_url,
        "prefix": "/api/remix",
    }


@router.get("/state")
def remix_state() -> dict[str, Any]:
    return status()


@router.get("/health")
def remix_health() -> dict[str, Any]:
    st = status()
    return {"ok": st["ready"], **st}


@router.post("/parse-tracklist")
def remix_parse_tracklist(body: ParseTracklistBody) -> dict[str, Any]:
    if not license_cleared():
        raise HTTPException(status_code=503, detail=status()["detail"])
    try:
        tracks = parse_tracklist(body.raw_reply)
    except PlaylistGenerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "count": len(tracks),
        "tracks": [{"artist": t.artist, "track": t.track} for t in tracks],
        "cover_supported": render_cover("Symon Remix", "preview") is not None,
    }
