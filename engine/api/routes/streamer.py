"""FastAPI router for SyMoNeuRaL Streamer (`/api/streamer/*`)."""
from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from engine.app.streamer import epg, safefetch, status as _domain_status, xtream
from engine.app.streamer.m3u import MAX_CHANNELS, parse_m3u
from engine.app.streamer.safefetch import BlockedURL, FetchError, Policy, Scrubber
from engine.app.streamer.sessions import (
    FFMPEG,
    MANAGER,
    MAX_SESSIONS,
    PLAYLIST_NAME,
    SEGMENT_RE,
    StreamerBusy,
    StreamerError,
)
from engine.app.streamer.xtream import XtreamCreds, XtreamError

log = logging.getLogger("symoneural.streamer")
router = APIRouter(tags=["streamer"])

MAX_PASTE = 0
TUNE_WAIT_SECONDS = 25.0


def status() -> dict:
    return _domain_status(ffmpeg=FFMPEG)


class PlaylistBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    url: str = ""
    text: str = ""


class XtreamBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    server: str = ""
    username: str = ""
    password: str = ""
    kinds: list[str] = Field(default_factory=lambda: ["live"])


class EpgBody(XtreamBody):
    stream_id: str = ""
    stream_ids: list[str] = Field(default_factory=list)
    limit: int = 0


class XmltvBody(XtreamBody):
    ids: list[str] = Field(default_factory=list)
    max_per_channel: int = 0


class TuneBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    url: str = ""
    label: str = ""
    username: str = ""
    password: str = ""
    release: str = ""


def _creds(body: XtreamBody) -> XtreamCreds:
    if not body.server.strip():
        raise HTTPException(400, "no server address given")
    if not body.username or not body.password:
        raise HTTPException(400, "username and password are both required")
    if len(body.server) > 512 or len(body.username) > 256 or len(body.password) > 256:
        raise HTTPException(400, "credentials are implausibly long")
    return XtreamCreds(server=body.server.strip(), username=body.username, password=body.password)


@router.post("/playlist", summary="Parse an M3U playlist supplied by URL or pasted text")
async def load_playlist(body: PlaylistBody) -> dict:
    text = body.text
    source = "pasted"
    if body.url.strip():
        source = "url"
        try:
            raw, _ctype, _target = await asyncio.to_thread(safefetch.fetch, body.url.strip(), Policy())
        except BlockedURL as exc:
            raise HTTPException(400, f"that playlist URL was refused: {exc}") from None
        except FetchError as exc:
            raise HTTPException(502, f"could not fetch that playlist: {exc}") from None
        text = raw.decode("utf-8", "replace")
    if not text.strip():
        raise HTTPException(400, "supply either a playlist URL or the playlist text")
    if MAX_PASTE and len(text) > MAX_PASTE:
        raise HTTPException(413, "playlist is too large")

    channels, truncated = await asyncio.to_thread(parse_m3u, text)
    groups: list[str] = []
    seen = set()
    for c in channels:
        if c.group and c.group not in seen:
            seen.add(c.group)
            groups.append(c.group)
    return {
        "source": source,
        "count": len(channels),
        "truncated": truncated,
        "limit": MAX_CHANNELS,
        "groups": groups,
        "channels": [c.__dict__ for c in channels],
    }


@router.post("/xtream/info", summary="Check an Xtream Codes account")
async def xtream_info(body: XtreamBody) -> dict:
    creds = _creds(body)
    try:
        return await asyncio.to_thread(xtream.panel_info, creds, Policy())
    except XtreamError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/xtream/channels", summary="Fetch an Xtream Codes catalogue")
async def xtream_channels(body: XtreamBody) -> dict:
    creds = _creds(body)
    kinds = tuple(k for k in body.kinds if k in ("live", "vod", "series")) or ("live",)
    try:
        entries, notes = await asyncio.to_thread(xtream.load_channels, creds, kinds, Policy())
    except XtreamError as exc:
        raise HTTPException(400, str(exc)) from None
    groups: list[str] = []
    seen = set()
    for e in entries:
        if e["group"] and e["group"] not in seen:
            seen.add(e["group"])
            groups.append(e["group"])
    return {"count": len(entries), "groups": groups, "notes": notes, "channels": entries}


EPG_CONCURRENCY = 6
EPG_MAX_IDS = 60


@router.post("/epg", summary="Programme guide for one channel or a grid of them")
async def epg_route(body: EpgBody) -> dict:
    creds = _creds(body)
    ids = [str(s).strip() for s in (body.stream_ids or []) if str(s).strip()]
    if body.stream_id.strip():
        ids.insert(0, body.stream_id.strip())
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise HTTPException(400, "give a stream_id, or stream_ids for a grid")
    if len(ids) > EPG_MAX_IDS:
        raise HTTPException(413, f"ask for at most {EPG_MAX_IDS} channels of guide at once")

    limit = body.limit or epg.DEFAULT_LIMIT
    gate = asyncio.Semaphore(EPG_CONCURRENCY)
    started = time.monotonic()

    async def one(sid: str) -> tuple[str, list[dict] | None, int, str]:
        async with gate:
            try:
                progs, dropped = await asyncio.to_thread(epg.short_epg, creds, sid, limit, Policy())
            except epg.EpgError as exc:
                return sid, None, 0, str(exc)
            return sid, [p.public() for p in progs], dropped, ""

    results = await asyncio.gather(*(one(s) for s in ids))
    channels: dict[str, list[dict]] = {}
    failed: dict[str, str] = {}
    dropped_total = 0
    for sid, progs, dropped, err in results:
        if progs is None:
            failed[sid] = err
            continue
        channels[sid] = progs
        dropped_total += dropped
    now = {
        sid: epg.now_next([epg.Programme(**{k: p[k] for k in ("start", "stop", "title", "desc")}) for p in progs])
        for sid, progs in channels.items()
    }
    return {
        "source": "get_short_epg",
        "asked": len(ids),
        "answered": len(channels),
        "limit": limit,
        "channels": channels,
        "now": now,
        "failed": failed,
        "dropped_no_clock": dropped_total,
        "server_time": int(time.time()),
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "note": "no guide, playlist or credential is stored on this box",
    }


@router.post("/epg/xmltv", summary="The whole account's guide as XMLTV")
async def epg_xmltv_route(body: XmltvBody) -> dict:
    creds = _creds(body)
    wanted = {str(i).strip() for i in body.ids if str(i).strip()} or None
    started = time.monotonic()
    try:
        guide, meta = await asyncio.to_thread(
            epg.xmltv_epg, creds, Policy(), wanted, max(0, int(body.max_per_channel or 0))
        )
    except epg.EpgError as exc:
        raise HTTPException(502, str(exc)) from None
    return {
        **meta,
        "asked": len(wanted) if wanted else 0,
        "guide": {k: [p.public() for p in v] for k, v in guide.items()},
        "now": {k: epg.now_next(v) for k, v in guide.items()},
        "server_time": int(time.time()),
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "note": "no guide, playlist or credential is stored on this box",
    }


@router.post("/tune", summary="Start a tuning session for one stream URL")
async def tune(body: TuneBody) -> dict:
    url = body.url.strip()
    if not url:
        raise HTTPException(400, "no stream URL given")
    if not FFMPEG:
        raise HTTPException(503, "ffmpeg is not installed on this machine")
    if body.release.strip():
        MANAGER.stop_session(body.release.strip())
    scrub = Scrubber([body.username, body.password])
    try:
        session = await asyncio.to_thread(MANAGER.start, url, body.label[:120], Policy(), scrub)
    except StreamerBusy as exc:
        raise HTTPException(503, str(exc)) from None
    except StreamerError as exc:
        raise HTTPException(400, str(exc)) from None

    deadline = time.monotonic() + TUNE_WAIT_SECONDS
    while time.monotonic() < deadline:
        if session.ready:
            session.state = "live" if session.state == "starting" else session.state
            break
        if session.state == "failed":
            MANAGER.stop_session(session.id)
            raise HTTPException(502, session.error or "the stream could not be opened")
        MANAGER.touch(session.id)
        await asyncio.sleep(0.25)
    else:
        if MANAGER.get(session.id) is None:
            raise HTTPException(502, session.error or "the transcoder stopped before producing playable output")
        return {**session.public(), "note": "no playable output yet; poll the session"}
    session.last_seen = time.monotonic()
    return session.public()


@router.get("/session/{sid}", summary="State of one tuning session")
async def session_state(sid: str) -> dict:
    s = MANAGER.touch(sid)
    if not s:
        raise HTTPException(404, "no such session")
    return s.public()


@router.delete("/session/{sid}", summary="Stop a tuning session")
async def session_stop(sid: str) -> dict:
    if not MANAGER.stop_session(sid):
        raise HTTPException(404, "no such session")
    return {"stopped": sid}


@router.post("/session/{sid}/stop", summary="Release a session on page unload")
async def session_release(sid: str) -> dict:
    return {"stopped": sid, "was_running": MANAGER.stop_session(sid)}


@router.get("/stream/{sid}/{name}", summary="HLS playlist and segments for a session")
async def stream_file(sid: str, name: str) -> Response:
    if name != PLAYLIST_NAME and not SEGMENT_RE.match(name):
        raise HTTPException(404, "no such file")
    s = MANAGER.touch(sid)
    if not s:
        raise HTTPException(404, "no such session")
    path = s.dir / name
    if not path.is_file():
        raise HTTPException(404, "not ready")
    media = (
        "application/vnd.apple.mpegurl"
        if name.endswith(".m3u8")
        else "video/mp2t" if name.endswith(".ts") else "video/iso.segment"
    )
    return FileResponse(
        path,
        media_type=media,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@router.get("/state", summary="Streamer capacity and live sessions")
async def state() -> dict:
    MANAGER.reap()
    sessions = MANAGER.list()
    return {
        "ffmpeg": bool(FFMPEG),
        "max_sessions": MAX_SESSIONS,
        "active": len(sessions),
        "sessions": [s.public() for s in sessions],
        "channels_stored": 0,
        "note": "no playlist or credential is stored on this box",
    }
