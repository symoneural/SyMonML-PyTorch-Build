"""NVIDIA Dynamo Diffusers Decoder worker (`ModelType.Images`).

Serves OpenAI `/v1/images/generations` through NVIDIA Dynamo's Rust Frontend with
`ModelInput.Text` + `ModelType.Images` (no HuggingFace asset fetch required at registration).

Backends:
  - `synthetic`: Zero-GPU deterministic valid RGBA PNG generator (fast CI & routing proof).
  - `sigils`: Wraps Symon's existing `engine/app/sigils/render.py` SSD-1B Diffusers renderer
    when explicitly selected.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import logging
import os
import struct
import sys
import time
import zlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logger = logging.getLogger(__name__)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def render_deterministic_png(prompt: str, *, width: int = 64, height: int = 64) -> bytes:
    """Create a valid, deterministic RGB PNG image seeded by `prompt` (stdlib-only, zero GPU)."""
    w = max(8, min(int(width), 256))
    h = max(8, min(int(height), 256))
    digest = hashlib.sha256(prompt.encode("utf-8")).digest()
    r0, g0, b0 = digest[0], digest[1], digest[2]
    r1, g1, b1 = digest[3], digest[4], digest[5]

    rows = bytearray()
    for y in range(h):
        rows.append(0)  # PNG filter type 0 (None)
        ty = y / max(1, h - 1)
        for x in range(w):
            tx = x / max(1, w - 1)
            r = int(r0 * (1.0 - tx) + r1 * tx) & 0xFF
            g = int(g0 * (1.0 - ty) + g1 * ty) & 0xFF
            b = int(b0 * (1.0 - 0.5 * (tx + ty)) + b1 * 0.5 * (tx + ty)) & 0xFF
            rows.extend((r, g, b))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit RGB
    idat = zlib.compress(bytes(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def parse_size(raw_size: str | None, default: tuple[int, int] = (64, 64)) -> tuple[int, int]:
    """Parse OpenAI `WxH` size strings safely with sane bounds."""
    if not raw_size or "x" not in str(raw_size).lower():
        return default
    parts = str(raw_size).lower().split("x", 1)
    try:
        w, h = int(parts[0]), int(parts[1])
        if 8 <= w <= 2048 and 8 <= h <= 2048:
            return w, h
    except ValueError:
        pass
    return default


class SymonDynamoDiffusersHandler:
    """Async Dynamo endpoint handler for `/v1/images/generations`."""

    def __init__(self, *, model_name: str = "symon-diffusers-fp8", backend: str = "synthetic") -> None:
        self.model_name = model_name
        self.backend = backend

    async def generate(self, request: dict[str, Any], _context: Any = None) -> AsyncIterator[dict[str, Any]]:
        prompt = str(request.get("prompt") or "Symon emblem").strip()
        w, h = parse_size(request.get("size"), default=(64, 64))
        n = max(1, min(int(request.get("n") or 1), 4))

        images: list[dict[str, Any]] = []
        for idx in range(n):
            png_bytes = await self._render_one(f"{prompt}#{idx}" if n > 1 else prompt, width=w, height=h)
            images.append({"b64_json": base64.b64encode(png_bytes).decode("ascii")})

        yield {
            "created": int(time.time()),
            "data": images,
            "output_format": "png",
            "size": f"{w}x{h}",
        }

    async def _render_one(self, prompt: str, *, width: int, height: int) -> bytes:
        if self.backend == "sigils":
            from engine.app.sigils.render import render_sigil_png

            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, lambda: render_sigil_png(prompt=prompt))
            if isinstance(result, dict) and result.get("png_bytes"):
                return bytes(result["png_bytes"])
        return render_deterministic_png(prompt, width=width, height=height)


async def run_symon_diffusers_worker(
    *,
    namespace: str = "symon",
    component: str = "diffusers",
    endpoint_name: str = "generate",
    model_name: str = "symon-diffusers-fp8",
    backend: str = "synthetic",
) -> None:
    """Register and serve the Symon Diffusers Decoder endpoint inside NVIDIA Dynamo."""
    from dynamo.llm import ModelInput, ModelType, WorkerType, register_model
    from dynamo.runtime import DistributedRuntime

    loop = asyncio.get_running_loop()
    discovery_backend = os.environ.get("DYN_DISCOVERY_BACKEND", "file")
    request_plane = os.environ.get("DYN_REQUEST_PLANE", "tcp")
    event_plane = os.environ.get("DYN_EVENT_PLANE", "zmq")

    runtime = DistributedRuntime(loop, discovery_backend, request_plane, event_plane=event_plane)
    endpoint = runtime.endpoint(f"{namespace}.{component}.{endpoint_name}")
    handler = SymonDynamoDiffusersHandler(model_name=model_name, backend=backend)

    await register_model(
        ModelInput.Text,
        ModelType.Images,
        endpoint,
        model_name,
        model_name,
        worker_type=WorkerType.Aggregated,
        needs=[],
        skip_model_assets=True,
    )
    logger.info(
        "Registered Symon Diffusers worker model=%s endpoint=%s.%s.%s backend=%s",
        model_name,
        namespace,
        component,
        endpoint_name,
        backend,
    )
    try:
        await endpoint.serve_endpoint(handler.generate, graceful_shutdown=True)
    finally:
        runtime.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Symon Diffusers Decoder worker for NVIDIA Dynamo")
    parser.add_argument("--namespace", default="symon")
    parser.add_argument("--component", default="diffusers")
    parser.add_argument("--endpoint", default="generate")
    parser.add_argument("--model-name", default="symon-diffusers-fp8")
    parser.add_argument("--backend", choices=("synthetic", "sigils"), default="synthetic")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import uvloop

    uvloop.install()
    try:
        asyncio.run(
            run_symon_diffusers_worker(
                namespace=args.namespace,
                component=args.component,
                endpoint_name=args.endpoint,
                model_name=args.model_name,
                backend=args.backend,
            )
        )
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
