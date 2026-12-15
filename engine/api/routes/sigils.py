"""FastAPI router for SyMoNeuRaL Sigils (`/api/sigils/*`)."""
from __future__ import annotations

import asyncio
import logging
import pathlib
import secrets
import tempfile
import time
from typing import Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from engine.app.sigils import PACKS, listen, matte, pipeline, png, render, segment, status as _domain_status, upload

_decode_b64 = pipeline.decode_b64
_encode = pipeline.encode_png
_finish = pipeline.finish_chroma
_matte_and_write = pipeline.matte_and_write
_write_segmented = pipeline.write_segmented

log = logging.getLogger("symoneural.sigils")
router = APIRouter(tags=["sigils"])

PROMPT_GATE: Callable[[str], bool] | None = None
_JOB = asyncio.Lock()
_inflight = 0
_last: dict | None = None
MAX_PROMPT_CHARS = 100_000


def _decode_b64_or_400(raw: str, what: str) -> bytes:
    try:
        return _decode_b64(raw, what)
    except pipeline.SigilsInputError as exc:
        raise HTTPException(400, str(exc)) from None


def status() -> dict:
    return _domain_status(busy=_inflight > 0)


class SigilRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    prompt: str = Field(..., max_length=MAX_PROMPT_CHARS, examples=["a raven perched, wings folded"])
    key: Literal["magenta", "green"] = Field("magenta")
    steps: int = Field(4, ge=1, le=100)
    size: int = Field(512, ge=256, le=1024, multiple_of=64)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


@router.get("/packs", summary="Themed starting prompts")
async def packs() -> dict:
    return {"schema": "sigil/packs/v1", "packs": PACKS, "suffix": render.SUFFIX, "keys": sorted(matte.KEYS)}


async def _render_locked(
    argv: list[str],
    *,
    raw: pathlib.Path,
    log_label: str,
    post_cpu,
    init: pathlib.Path | None = None,
) -> tuple[float, float, dict]:
    global _inflight
    async with _JOB:
        _inflight += 1
        try:
            try:
                rc, err, wait_s, render_s = await render.run(argv)
            except render.Busy as exc:
                raise HTTPException(503, f"Something else is using the GPU right now: {exc}") from None
            if rc != 0 or not raw.is_file():
                log.error("%s failed rc=%s: %s", log_label, rc, err.decode("utf-8", "replace")[-800:])
                raise HTTPException(500, "The render failed.")
            result = await asyncio.to_thread(post_cpu)
        finally:
            _inflight -= 1
            raw.unlink(missing_ok=True)
            if init is not None:
                init.unlink(missing_ok=True)
    return wait_s, render_s, result


@router.post("/render", summary="Render one sticker with a transparent background")
async def make(body: SigilRequest) -> dict:
    global _last
    subject = body.prompt.strip()
    if not subject:
        raise HTTPException(400, "Say what the sticker should be of.")
    if not render.weights_present():
        raise HTTPException(503, "The image engine is not installed on this box.")
    prompt = render.compose(subject, body.key)
    if PROMPT_GATE is not None and PROMPT_GATE(prompt):
        raise HTTPException(400, "That prompt was refused by the gate this box is running.")

    seed = body.seed if body.seed is not None else secrets.randbelow(2**31 - 1)
    stamp = int(time.time() * 1000)
    raw = render.RENDERS / render.raw_name(stamp, seed)
    out = render.RENDERS / render.output_name(stamp, seed)

    wait_s, render_s, result = await _render_locked(
        render.build_argv(prompt, raw, seed, body.steps, body.size),
        raw=raw,
        log_label="sigil render",
        post_cpu=lambda: _finish(
            raw,
            out,
            body.key,
            {"model": render.MODEL_NAME, "seed": seed, "steps": body.steps, "size": body.size, "prompt": prompt},
        ),
    )

    doc = {
        "schema": "sigil/result/v1",
        "url": f"/api/gen/{out.name}",
        "subject": subject,
        "prompt": prompt,
        "suffix": render.SUFFIX.format(key=body.key, hex=render.KEY_HEX[body.key]),
        "model": render.MODEL_NAME,
        "seed": seed,
        "steps": body.steps,
        "size": body.size,
        "bytes": result["bytes"],
        "queued_seconds": round(wait_s, 2),
        "render_seconds": round(render_s, 2),
        "matte_seconds": result["matte_seconds"],
        "note": "the url is ephemeral -- renders are pruned to the newest 60, so keep the bytes rather than the link",
        **result["stats"],
    }
    _last = {
        k: doc[k]
        for k in ("key", "size", "steps", "render_seconds", "matte_seconds", "transparent_fraction", "degenerate", "bytes")
    }
    _last["at"] = time.time()
    return doc


class ImageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    image_base64: str
    mode: Literal["cutout", "redraw"] = "cutout"
    prompt: str = Field("", max_length=MAX_PROMPT_CHARS)
    strength: float = Field(upload.DEFAULT_STRENGTH, ge=0.2, le=upload.MAX_STRENGTH)
    key: Literal["magenta", "green"] = "magenta"
    steps: int = Field(4, ge=1, le=100)
    size: int = Field(512, ge=256, le=1024, multiple_of=64)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


class AudioRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    audio_base64: str
    key: Literal["magenta", "green"] = "magenta"
    steps: int = Field(4, ge=1, le=100)
    size: int = Field(512, ge=256, le=1024, multiple_of=64)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


@router.post("/from-image", summary="A sticker from a picture: background removed, or re-drawn")
async def from_image(body: ImageRequest) -> dict:
    global _inflight, _last
    blob = _decode_b64_or_400(body.image_base64, "picture")
    if not blob:
        raise HTTPException(400, "That picture was empty.")

    stamp = int(time.time() * 1000)
    seed = body.seed if body.seed is not None else secrets.randbelow(2**31 - 1)
    render.RENDERS.mkdir(parents=True, exist_ok=True)
    out = render.RENDERS / render.output_name(stamp, seed)

    if body.mode == "cutout":
        started = time.monotonic()
        segment_s = None
        with tempfile.TemporaryDirectory() as tmp:
            norm = pathlib.Path(tmp) / "in.png"
            try:
                await upload.normalise(blob, norm, body.size, square=False)
            except upload.Undecodable as exc:
                raise HTTPException(400, str(exc)) from None

            provenance = {"mode": "cutout", "source": "an uploaded picture, background removed"}
            result = None
            if segment.installed():
                cut = pathlib.Path(tmp) / "cut.png"
                try:
                    seg = await segment.cut_file(norm, cut)
                    segment_s = seg["seconds"]
                    width, height, planes = png.read(cut.read_bytes())
                    provenance["matte"] = seg["model"]
                    result = await asyncio.to_thread(
                        _write_segmented, width, height, planes, out, body.key, provenance, seg
                    )
                except segment.Unavailable as exc:
                    log.warning("cutout fell back to the chroma key: %s", exc)
            if result is None:
                width, height, planes = png.read(norm.read_bytes())
                provenance["matte"] = "chroma"
                result = await asyncio.to_thread(
                    _matte_and_write, width, height, planes, out, body.key, provenance
                )
        doc = {
            "schema": "sigil/result/v1",
            "url": f"/api/gen/{out.name}",
            "mode": "cutout",
            "size": body.size,
            "width": width,
            "height": height,
            "bytes": result["bytes"],
            "decode_seconds": round(time.monotonic() - started - (segment_s or 0), 3),
            "segment_seconds": segment_s,
            "matte_seconds": result["matte_seconds"],
            "model": None,
            "gpu": False,
            "note": (
                "this is your own picture with its background removed -- nothing was "
                "generated, and the card was never taken. the url is ephemeral: "
                "renders are pruned to the newest 60, so keep the bytes not the link"
            ),
            **result["stats"],
        }
        _last = {
            "mode": "cutout",
            "size": body.size,
            "matte_seconds": result["matte_seconds"],
            "transparent_fraction": doc["transparent_fraction"],
            "degenerate": doc["degenerate"],
            "bytes": doc["bytes"],
            "at": time.time(),
        }
        return doc

    if not render.weights_present():
        raise HTTPException(503, "The image engine is not installed on this box.")
    prompt = render.compose_redraw(body.prompt)
    if PROMPT_GATE is not None and PROMPT_GATE(prompt):
        raise HTTPException(400, "That prompt was refused by the gate this box is running.")
    raw = render.RENDERS / render.raw_name(stamp, seed)
    init = render.RENDERS / f"sigil-init-{stamp}-{seed}.png"

    async with _JOB:
        _inflight += 1
        try:
            try:
                await upload.normalise(blob, init, body.size, square=True)
            except upload.Undecodable as exc:
                raise HTTPException(400, str(exc)) from None
            try:
                rc, err, wait_s, render_s = await render.run(
                    render.build_argv(prompt, raw, seed, body.steps, body.size, init=init, strength=body.strength)
                )
            except render.Busy as exc:
                raise HTTPException(503, f"Something else is using the GPU right now: {exc}") from None
            if rc != 0 or not raw.is_file():
                log.error("sigil redraw failed rc=%s: %s", rc, err.decode("utf-8", "replace")[-800:])
                raise HTTPException(500, "The render failed.")
            provenance = {
                "model": render.MODEL_NAME,
                "seed": seed,
                "steps": body.steps,
                "prompt": prompt,
                "strength": body.strength,
                "mode": "redraw",
                "source": "seeded by an uploaded picture",
            }
            result = None
            if segment.installed():
                with tempfile.TemporaryDirectory() as tmp:
                    cut = pathlib.Path(tmp) / "cut.png"
                    try:
                        seg = await segment.cut_file(raw, cut)
                        width, height, planes = png.read(cut.read_bytes())
                        provenance["matte"] = seg["model"]
                        result = await asyncio.to_thread(
                            _write_segmented, width, height, planes, out, body.key, provenance, seg
                        )
                        matte_seconds_extra = seg["seconds"]
                    except segment.Unavailable as exc:
                        log.warning("redraw fell back to the chroma key: %s", exc)
            if result is None:
                provenance["matte"] = "chroma"
                matte_seconds_extra = None
                result = await asyncio.to_thread(_finish, raw, out, body.key, provenance)
        finally:
            _inflight -= 1
            raw.unlink(missing_ok=True)
            init.unlink(missing_ok=True)

    doc = {
        "schema": "sigil/result/v1",
        "url": f"/api/gen/{out.name}",
        "mode": "redraw",
        "prompt": prompt,
        "suffix": render.REDRAW_SUFFIX,
        "model": render.MODEL_NAME,
        "gpu": True,
        "seed": seed,
        "steps": body.steps,
        "strength": body.strength,
        "size": body.size,
        "bytes": result["bytes"],
        "queued_seconds": round(wait_s, 2),
        "render_seconds": round(render_s, 2),
        "matte_seconds": result["matte_seconds"],
        "segment_seconds": matte_seconds_extra,
        "note": (
            "a re-draw seeded by your picture, not a copy of it. the url is ephemeral "
            "-- renders are pruned to the newest 60, so keep the bytes not the link"
        ),
        **result["stats"],
    }
    _last = {
        "mode": "redraw",
        "size": body.size,
        "steps": body.steps,
        "render_seconds": doc["render_seconds"],
        "matte_seconds": result["matte_seconds"],
        "transparent_fraction": doc["transparent_fraction"],
        "degenerate": doc["degenerate"],
        "bytes": doc["bytes"],
        "at": time.time(),
    }
    return doc


@router.post("/from-audio", summary="A sticker from speech: say what it should be of")
async def from_audio(body: AudioRequest) -> dict:
    global _last
    blob = _decode_b64_or_400(body.audio_base64, "recording")
    if not blob:
        raise HTTPException(400, "That recording was empty.")
    if not listen.installed():
        raise HTTPException(503, "Speech-to-text is not installed on this box.")
    if not render.weights_present():
        raise HTTPException(503, "The image engine is not installed on this box.")

    try:
        heard = await listen.transcribe(blob)
    except listen.Unheard:
        raise HTTPException(400, "There was no speech in that recording.") from None
    except listen.Undecodable as exc:
        raise HTTPException(400, str(exc)) from None

    subject = heard["subject"]
    prompt = render.compose(subject, body.key)
    if PROMPT_GATE is not None and PROMPT_GATE(prompt):
        raise HTTPException(400, "That prompt was refused by the gate this box is running.")

    seed = body.seed if body.seed is not None else secrets.randbelow(2**31 - 1)
    stamp = int(time.time() * 1000)
    raw = render.RENDERS / render.raw_name(stamp, seed)
    out = render.RENDERS / render.output_name(stamp, seed)

    wait_s, render_s, result = await _render_locked(
        render.build_argv(prompt, raw, seed, body.steps, body.size),
        raw=raw,
        log_label="sigil audio render",
        post_cpu=lambda: _finish(
            raw,
            out,
            body.key,
            {"model": render.MODEL_NAME, "seed": seed, "steps": body.steps, "prompt": prompt, "mode": "speech"},
        ),
    )

    doc = {
        "schema": "sigil/result/v1",
        "url": f"/api/gen/{out.name}",
        "mode": "speech",
        "heard": heard["transcript"],
        "subject": subject,
        "prompt": prompt,
        "suffix": render.SUFFIX.format(key=body.key, hex=render.KEY_HEX[body.key]),
        "model": render.MODEL_NAME,
        "asr_model": heard["model"],
        "path": heard["path"],
        "gpu": True,
        "seed": seed,
        "steps": body.steps,
        "size": body.size,
        "bytes": result["bytes"],
        "audio_seconds": heard["audio_seconds"],
        "decode_seconds": heard["decode_seconds"],
        "transcribe_seconds": heard["transcribe_seconds"],
        "queued_seconds": round(wait_s, 2),
        "render_seconds": round(render_s, 2),
        "matte_seconds": result["matte_seconds"],
        "note": "the url is ephemeral -- renders are pruned to the newest 60, so keep the bytes rather than the link",
        **result["stats"],
    }
    _last = {
        "mode": "speech",
        "size": body.size,
        "steps": body.steps,
        "transcribe_seconds": heard["transcribe_seconds"],
        "render_seconds": doc["render_seconds"],
        "matte_seconds": result["matte_seconds"],
        "transparent_fraction": doc["transparent_fraction"],
        "degenerate": doc["degenerate"],
        "bytes": doc["bytes"],
        "at": time.time(),
    }
    return doc


@router.get("/state", summary="What this surface can do, and what it last did")
async def state() -> dict:
    return {
        "schema": "sigil/state/v1",
        "installed": render.weights_present(),
        "surface": render.SURFACE,
        "busy": _inflight > 0,
        "keys": sorted(matte.KEYS),
        "matte": {
            "generated": "chroma key, CPU, standard library only",
            "photographic": (
                f"{segment.DEFAULT_MODEL}, CPU, in its own venv"
                if segment.installed()
                else "chroma key -- segmentation is not installed, and it is measurably worse on photographs"
            ),
            "rule": "key what the surface painted, segment what it did not",
        },
        "inputs": {"text": render.weights_present(), "image": upload.available(), "audio": listen.installed()},
        "image": upload.state(),
        "audio": listen.state(),
        "segmentation": segment.state(),
        "last": _last,
    }
