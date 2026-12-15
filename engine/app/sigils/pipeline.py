"""Stateless matte, segmentation, base64 decode, and PNG provenance helpers for Sigils."""

from __future__ import annotations

import base64
import binascii
import pathlib
import time

from . import matte, png


class SigilsInputError(ValueError):
    """Domain validation error for invalid base64 or encoded image payloads."""


def decode_b64(raw: str, what: str) -> bytes:
    """Base64 in, bytes out, stripping any browser `data:` URL prefix."""
    blob = raw.strip()
    if blob.startswith("data:"):
        _head, _sep, blob = blob.partition(",")
    try:
        return base64.b64decode(blob, validate=True)
    except (binascii.Error, ValueError):
        raise SigilsInputError(f"that {what} was not valid base64") from None


def encode_png(width: int, height: int, rgba: list[bytes], key: str, provenance: dict) -> bytes:
    """Attach provenance tEXt chunks and encode RGBA planes as PNG."""
    text = {
        "Software": "SyMoNeuRaL Sigils",
        "Canvas": f"{width}x{height}",
        "Key": key,
        "Mode": str(provenance.get("mode", "render")),
    }
    for field in ("Model", "Seed", "Steps", "Prompt", "Strength", "Source", "Matte"):
        value = provenance.get(field.lower())
        if value is not None:
            text[field] = str(value)
    return png.write_rgba(width, height, rgba, text)


def matte_and_write(
    width: int,
    height: int,
    planes: list[bytes],
    out: pathlib.Path,
    key: str,
    provenance: dict,
) -> dict:
    """Apply chroma matte + provenance encoding and write RGBA PNG."""
    started = time.monotonic()
    rgba, stats = matte.cut(width, height, planes, key)
    stats["matte"] = "chroma"
    blob = encode_png(width, height, rgba, key, provenance)
    out.write_bytes(blob)
    elapsed = time.monotonic() - started
    return {"bytes": len(blob), "matte_seconds": round(elapsed, 3), "stats": stats}


def finish_chroma(raw: pathlib.Path, out: pathlib.Path, key: str, provenance: dict) -> dict:
    """Decode raw render PNG, chroma-key background, and write transparent RGBA PNG."""
    width, height, planes = png.read(raw.read_bytes())
    return matte_and_write(width, height, planes, out, key, provenance)


def write_segmented(
    width: int,
    height: int,
    rgba: list[bytes],
    out: pathlib.Path,
    key: str,
    provenance: dict,
    seg: dict,
) -> dict:
    """Re-encode an alpha channel produced by `segment.py` with uniform provenance chunks."""
    started = time.monotonic()
    blob = encode_png(width, height, rgba, key, provenance)
    out.write_bytes(blob)
    stats = {
        "key": key,
        "field_rgb": None,
        "opaque_fraction": seg["opaque_fraction"],
        "transparent_fraction": seg["transparent_fraction"],
        "edge_pixels": None,
        "degenerate": seg["degenerate"],
        "matte": seg["model"],
    }
    return {
        "bytes": len(blob),
        "matte_seconds": round(time.monotonic() - started, 3),
        "stats": stats,
    }
