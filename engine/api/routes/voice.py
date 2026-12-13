"""FastAPI router for SyMoNeuRaL Voice (`/api/voice/*`)."""
from __future__ import annotations

import base64
import binascii
import email.policy
import json
import re
import tempfile
from email.parser import BytesParser
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request

from engine.app.voice import asr, enabled, status, token_ok, tts

router = APIRouter(tags=["voice"])

_SUFFIX_OK = re.compile(r"^\.[A-Za-z0-9]{1,8}$")


def _off() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="voice surface is off — set SYMONEURAL_VOICE_ENABLED=1 (the literal string 1, not "
               "true) and SYMONEURAL_VOICE_TOKEN in ops/symoneural-api.service, then "
               "sudo systemctl daemon-reload && sudo systemctl restart symoneural-api",
    )


def _require(token: str | None) -> None:
    if not enabled():
        raise _off()
    if not token_ok(token):
        raise HTTPException(status_code=401, detail="X-Symoneural-Token missing or wrong")


def _safe_suffix(filename: str | None) -> str:
    if not filename:
        return ".bin"
    suffix = Path(filename).suffix
    return suffix if _SUFFIX_OK.match(suffix) else ".bin"


@router.get("/state", summary="What this box can hear and whether it can speak")
def state() -> dict:
    if not enabled():
        raise _off()
    ready, why = asr.installed()
    return {
        "enabled": True,
        "asr": {
            "available": ready,
            "problem": why or None,
            "engine": "whisper.cpp, CPU build (GGML_CUDA=OFF)",
            "model": asr.MODEL.name if asr.MODEL.is_file() else None,
            "threads": asr.THREADS,
            "concurrency": asr.CONCURRENCY,
            "queued": asr.queue_depth(),
            "window_s": asr.WINDOW_S,
            "measured_ms_short_utterance": 650,
            "measured_note": "flat ~0.65 s for anything under 30 s — whisper encodes a padded "
                             "30 s window, so cost steps per window and never per second",
        },
        "tts": tts.state(),
        "gpu": "never — this surface takes no governor lease, like RavenCalc",
        "unit": status(),
    }


def _extract_multipart_audio(content_type: str, body: bytes) -> tuple[bytes, str | None]:
    header_msg = BytesParser(policy=email.policy.default).parsebytes(
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", "replace")
    )
    boundary = header_msg.get_boundary()
    if not boundary:
        raise HTTPException(status_code=400, detail="malformed multipart boundary")

    delim = b"--" + boundary.encode("latin-1")
    fallback: tuple[bytes, str | None] | None = None
    for seg in body.split(delim)[1:]:
        if seg.startswith(b"--"):
            break
        if seg.startswith(b"\r\n"):
            seg = seg[2:]
        elif seg.startswith(b"\n"):
            seg = seg[1:]
        if seg.endswith(b"\r\n"):
            seg = seg[:-2]
        elif seg.endswith(b"\n"):
            seg = seg[:-1]

        head_raw, sep, payload = seg.partition(b"\r\n\r\n")
        if not sep:
            head_raw, sep, payload = seg.partition(b"\n\n")
        if not sep:
            continue
        part_headers = BytesParser(policy=email.policy.default).parsebytes(head_raw + b"\r\n\r\n")
        field_name = part_headers.get_param("name", header="content-disposition")
        filename = part_headers.get_filename()
        if field_name == "audio":
            return payload, filename
        if fallback is None and filename is not None:
            fallback = (payload, filename)

    if fallback is not None:
        return fallback
    raise HTTPException(status_code=400, detail="missing multipart audio field")


async def _read_audio_request(request: Request) -> tuple[bytes, str | None]:
    content_type = request.headers.get("content-type", "")
    ct_lower = content_type.split(";", 1)[0].strip().lower()
    body = await request.body()

    if ct_lower == "multipart/form-data":
        return _extract_multipart_audio(content_type, body)
    if ct_lower == "application/json":
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=f"invalid JSON payload: {exc}") from None
        raw_b64 = payload.get("audio_base64") if isinstance(payload, dict) else None
        if not isinstance(raw_b64, str):
            raise HTTPException(status_code=400, detail="missing audio_base64 field")
        blob = raw_b64.strip()
        if blob.startswith("data:"):
            _, _, blob = blob.partition(",")
        try:
            decoded = base64.b64decode(blob, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=400, detail="invalid audio_base64 payload") from None
        filename = payload.get("filename") if isinstance(payload.get("filename"), str) else None
        return decoded, filename

    return body, request.headers.get("x-filename")


@router.post("/transcribe", summary="Speech to text, on the CPU, without queueing for the GPU")
async def transcribe(
    request: Request,
    x_symoneural_token: str | None = Header(default=None, alias="X-Symoneural-Token"),
    x_sym_token: str | None = Header(
        default=None,
        alias="X-Sym-Token",
        description="Legacy header name still accepted; prefer X-Symoneural-Token.",
    ),
) -> dict:
    _require(x_symoneural_token or x_sym_token)
    raw_audio, filename = await _read_audio_request(request)
    if not raw_audio:
        raise HTTPException(status_code=400, detail="that upload was empty")

    with tempfile.TemporaryDirectory(prefix="symvoice-") as tmp:
        work = Path(tmp)
        src = work / f"upload{_safe_suffix(filename)}"
        src.write_bytes(raw_audio)
        received = src.stat().st_size
        try:
            result = await asr.transcribe(src, work)
        except asr.AsrUnavailable as exc:
            raise HTTPException(status_code=503, detail=exc.message) from exc
        except asr.AsrError as exc:
            detail = exc.message + (f" — {exc.detail}" if exc.detail else "")
            raise HTTPException(status_code=400, detail=detail) from exc
        return {"bytes_in": received, **result}


@router.post("/speak", summary="Text to speech — not built; says so rather than faking it")
def speak(
    x_symoneural_token: str | None = Header(default=None, alias="X-Symoneural-Token"),
    x_sym_token: str | None = Header(
        default=None,
        alias="X-Sym-Token",
        description="Legacy header name still accepted; prefer X-Symoneural-Token.",
    ),
) -> dict:
    _require(x_symoneural_token or x_sym_token)
    half = tts.state()
    fix = half["install"] or "write the synthesis path in engine/app/voice/tts.py"
    raise HTTPException(status_code=503, detail=f"{half['problem']}. To close it: {fix}")
