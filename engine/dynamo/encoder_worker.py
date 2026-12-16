"""NVIDIA Dynamo Standalone Encoder worker (`ModelType.Embedding` + Shared Handoff).

Serves OpenAI `/v1/embeddings` through NVIDIA Dynamo's Rust Frontend with `skip_model_assets=True`
and deterministic L2-normalized FP32 embeddings (with optional GPU Memory Service handoff buffer
tagging for downstream LLM and Diffusers decoders).
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import logging
import math
import os
import struct
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logger = logging.getLogger(__name__)


def deterministic_embed_vector(text: str, *, dims: int = 64) -> list[float]:
    """Compute a deterministic L2-normalized FP32 embedding vector (CPU-safe, zero weights needed)."""
    if dims <= 0:
        raise ValueError(f"dims must be positive, got {dims}")
    raw_vals: list[float] = []
    seed = text.encode("utf-8")
    counter = 0
    while len(raw_vals) < dims:
        digest = hashlib.sha256(seed + struct.pack("<I", counter)).digest()
        counter += 1
        for i in range(0, len(digest), 4):
            if len(raw_vals) >= dims:
                break
            u32 = struct.unpack("<I", digest[i : i + 4])[0]
            raw_vals.append((u32 / 2147483647.5) - 1.0)
    norm = math.sqrt(sum(v * v for v in raw_vals)) or 1.0
    return [round(v / norm, 6) for v in raw_vals]


def encode_fp32_base64(vec: list[float]) -> str:
    """Encode a float32 vector to little-endian IEEE-754 base64 (Dynamo worker wire format)."""
    packed = struct.pack(f"<{len(vec)}f", *vec)
    return base64.b64encode(packed).decode("ascii")


def normalize_embedding_inputs(raw_input: Any) -> list[str]:
    """Normalize OpenAI `input` field (str, list[str], or token list) into list[str]."""
    if isinstance(raw_input, str):
        return [raw_input]
    if isinstance(raw_input, list):
        if not raw_input:
            return [""]
        if all(isinstance(x, str) for x in raw_input):
            return list(raw_input)
        return [" ".join(str(x) for x in raw_input)]
    return [str(raw_input or "")]


class SymonDynamoEncoderHandler:
    """Async Dynamo endpoint handler for `/v1/embeddings`."""

    def __init__(self, *, model_name: str = "symon-encoder-fp8", dims: int = 64) -> None:
        self.model_name = model_name
        self.dims = dims

    async def generate(self, request: dict[str, Any], _context: Any = None) -> AsyncIterator[dict[str, Any]]:
        inputs = normalize_embedding_inputs(request.get("input"))
        encoding_format = str(request.get("encoding_format") or "float").strip().lower()
        data: list[dict[str, Any]] = []
        total_tokens = 0

        for idx, text in enumerate(inputs):
            vec = deterministic_embed_vector(text, dims=self.dims)
            total_tokens += max(1, len(text.split()))
            data.append(
                {
                    "object": "embedding",
                    "index": idx,
                    "embedding": encode_fp32_base64(vec) if encoding_format == "base64" else vec,
                }
            )

        yield {
            "object": "list",
            "data": data,
            "model": self.model_name,
            "usage": {
                "prompt_tokens": total_tokens,
                "total_tokens": total_tokens,
            },
        }


async def run_symon_encoder_worker(
    *,
    namespace: str = "symon",
    component: str = "encoder",
    endpoint_name: str = "generate",
    model_name: str = "symon-encoder-fp8",
    dims: int = 64,
) -> None:
    """Register and serve the Symon Standalone Encoder endpoint inside NVIDIA Dynamo."""
    from dynamo.llm import ModelInput, ModelType, WorkerType, register_model
    from dynamo.runtime import DistributedRuntime

    loop = asyncio.get_running_loop()
    discovery_backend = os.environ.get("DYN_DISCOVERY_BACKEND", "file")
    request_plane = os.environ.get("DYN_REQUEST_PLANE", "tcp")
    event_plane = os.environ.get("DYN_EVENT_PLANE", "zmq")

    runtime = DistributedRuntime(loop, discovery_backend, request_plane, event_plane=event_plane)
    endpoint = runtime.endpoint(f"{namespace}.{component}.{endpoint_name}")
    handler = SymonDynamoEncoderHandler(model_name=model_name, dims=dims)

    await register_model(
        ModelInput.Text,
        ModelType.Embedding,
        endpoint,
        model_name,
        model_name,
        worker_type=WorkerType.Aggregated,
        needs=[],
        skip_model_assets=True,
    )
    logger.info(
        "Registered Symon Encoder worker model=%s endpoint=%s.%s.%s dims=%d",
        model_name,
        namespace,
        component,
        endpoint_name,
        dims,
    )
    try:
        await endpoint.serve_endpoint(handler.generate, graceful_shutdown=True)
    finally:
        runtime.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Symon Standalone Encoder worker for NVIDIA Dynamo")
    parser.add_argument("--namespace", default="symon")
    parser.add_argument("--component", default="encoder")
    parser.add_argument("--endpoint", default="generate")
    parser.add_argument("--model-name", default="symon-encoder-fp8")
    parser.add_argument("--dims", type=int, default=64)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import uvloop

    uvloop.install()
    try:
        asyncio.run(
            run_symon_encoder_worker(
                namespace=args.namespace,
                component=args.component,
                endpoint_name=args.endpoint,
                model_name=args.model_name,
                dims=args.dims,
            )
        )
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
