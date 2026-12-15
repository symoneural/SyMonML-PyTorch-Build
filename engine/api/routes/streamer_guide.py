"""FastAPI router for SyMoNeuRaL Streamer Guide (`/api/streamer/guide/*`)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from engine.app.streamer.guide import (
    ModelUnusable,
    apply_filter,
    catalogue,
    filter_from_question,
    status,
    unit_state,
)

log = logging.getLogger("symoneural.guide")
router = APIRouter(tags=["guide"])

MAX_CHANNELS = 40_000
ASK_MODEL: Callable[[str], str] | None = None
_RELAX_ORDER = ("kind", "match")


class Channel(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = ""
    group: str = ""
    kind: str = ""
    url: str = ""


class FilterBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    question: str = ""
    channels: list[Channel] = Field(default_factory=list)
    use_model: bool = False
    apply: bool = False


class CatalogueBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    channels: list[Channel] = Field(default_factory=list)


def _channels(body_channels: list[Channel]) -> list[dict]:
    if not body_channels:
        raise HTTPException(400, "send the channel list to filter; this box stores none")
    if len(body_channels) > MAX_CHANNELS:
        raise HTTPException(413, f"more than {MAX_CHANNELS:,} channels in one request")
    return [c.model_dump() for c in body_channels]


def _relax(chans: list[dict], filt: dict) -> tuple[list[dict], dict, list[str]]:
    matched = apply_filter(chans, filt)
    if matched:
        return matched, filt, []
    live = [k for k in ("kind", "match", "groups") if filt.get(k)]
    if len(live) < 2:
        return matched, filt, []
    relaxed = dict(filt)
    dropped: list[str] = []
    for key in _RELAX_ORDER:
        if not relaxed.get(key):
            continue
        remaining = [k for k in ("kind", "match", "groups") if relaxed.get(k)]
        if len(remaining) < 2:
            break
        was = relaxed[key]
        relaxed = {**relaxed, key: None if key == "kind" else []}
        dropped.append(f"{key}={was}" if key == "kind" else f"{key}={', '.join(was)}")
        matched = apply_filter(chans, relaxed)
        if matched:
            return matched, relaxed, dropped
    return matched, relaxed, dropped


def _relax_note(dropped: list[str], n: int) -> str:
    what = " and then ".join(dropped)
    return (
        f" \u2014 nothing matched all of that, so {what} was set aside and this is "
        f"what is left ({n} channel{'s' if n != 1 else ''}). Nothing was filtered out "
        f"on this box; the combination simply had no members."
    )


@router.post("/catalogue", summary="Kinds, groups and group clusters for a channel list")
async def catalogue_route(body: CatalogueBody) -> dict:
    chans = _channels(body.channels)
    return await asyncio.to_thread(catalogue, chans)


@router.post("/filter", summary="Turn a question into a channel filter")
async def filter_route(body: FilterBody) -> dict:
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(400, "ask a question")
    chans = _channels(body.channels)

    cat = await asyncio.to_thread(catalogue, chans)
    ask = ASK_MODEL if (body.use_model and ASK_MODEL is not None) else None

    def _run() -> dict:
        return filter_from_question(
            question,
            kinds=list(cat.get("kinds", {}).keys()),
            groups=[c.get("group", "") for c in chans],
            names=[c.get("name", "") for c in chans],
            clusters=cat.get("groups"),
            ask_model=ask,
        )

    try:
        filt = await asyncio.to_thread(_run)
    except ModelUnusable as exc:
        raise HTTPException(502, f"the model half failed: {exc}") from None

    out: dict[str, Any] = {
        **filt,
        "model_offered": ASK_MODEL is not None,
        "model_asked": ask is not None,
    }
    if body.apply:
        matched, used, dropped = await asyncio.to_thread(_relax, chans, filt)
        out["count"] = len(matched)
        out["channels"] = matched
        out["relaxed"] = dropped
        if dropped:
            out.update({k: used[k] for k in ("kind", "match", "groups") if k in used})
            out["why"] = str(out.get("why", "")) + _relax_note(dropped, len(matched))
    return out


@router.get("/state", summary="What Guide can do on this box right now")
async def state() -> dict:
    state_, detail = unit_state()
    return {
        "state": state_,
        "detail": detail,
        "model_available": ASK_MODEL is not None,
        "channels_known": 0,
        "max_channels_per_request": MAX_CHANNELS,
        "note": "no playlist, credential or question is stored on this box",
    }
