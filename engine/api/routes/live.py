"""FastAPI router for SyMoNeuRaL Live (`/api/live/*`)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from engine.app.live import bridge, enabled, hls, public_scene, status

router = APIRouter(tags=["live"])


@router.get("/state", summary="Is he live, what is on disk, and what OBS last reported")
def state() -> dict:
    if not enabled():
        return {
            "enabled": False,
            "live": None,
            "vods": 0,
            "obs": None,
            "detail": "the live surface is off — unset SYMONEURAL_LIVE_ENABLED (or set it to 1) and restart",
        }

    sessions = hls.scan()
    current = next((s for s in sessions if s.state == "live" and s.servable), None)
    obs_state = bridge.state()
    if not public_scene():
        obs_state["scene"] = None
        obs_state["scene_withheld"] = True

    unservable = [{"name": s.name, "detail": s.detail} for s in sessions if not s.servable]
    return {
        "enabled": True,
        "live": current.as_dict() if current else None,
        "vods": sum(1 for s in sessions if s.state in ("finished", "abandoned") and s.servable),
        "sessions": len(sessions),
        "unservable": unservable,
        "obs": obs_state,
        "usage": hls.usage(),
    }


@router.get("/now", summary="The playlist being written right now")
def now() -> dict:
    if not enabled():
        raise HTTPException(503, "the live surface is off")
    current = hls.live_session()
    if current is None:
        raise HTTPException(404, "nothing is being recorded right now")
    return current.as_dict()


@router.get("/vods", summary="Everything watchable after the fact, newest first")
def vod_list() -> dict:
    if not enabled():
        return {"enabled": False, "items": [], "count": 0}
    items = [s.as_dict() for s in hls.vods()]
    return {"enabled": True, "items": items, "count": len(items)}


@router.get("/usage", summary="What the recordings cost on disk")
def usage() -> dict:
    return hls.usage()


@router.get(
    "/hls/{name}",
    summary="A playlist or one of its segments",
    responses={
        200: {"content": {"application/vnd.apple.mpegurl": {}, "video/mp2t": {}}},
        404: {"description": "No such playlist or segment"},
    },
)
def hls_file(name: str) -> FileResponse:
    if not enabled():
        raise HTTPException(503, "the live surface is off")
    path = hls.resolve(name)
    if path is None:
        raise HTTPException(404, "No such playlist or segment.")

    if path.suffix == ".m3u8":
        return FileResponse(path, media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
    media = {".ts": "video/mp2t", ".m4s": "video/iso.segment", ".mp4": "video/mp4"}.get(
        path.suffix, "application/octet-stream"
    )
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=31536000, immutable"})


__all__ = ["enabled", "hls_file", "now", "router", "state", "status", "usage", "vod_list"]
