"""NVIDIA Dynamo LLM Decoder worker bridging SymonStack into Dynamo's Rust Frontend.

Registers a `ModelInput.Text` + `ModelType.Chat | ModelType.Completions` worker using
`skip_model_assets=True` (zero HuggingFace downloads required) over local file discovery
(`DYN_DISCOVERY_BACKEND=file`, `DYN_EVENT_PLANE=zmq` — zero etcd/NATS on single-node SYMON).

Backends:
  - `echo`: Deterministic zero-GPU streaming responder for CI, routing, and frontend proofs.
  - `stdio`: Bridges to Symon's native `symon-stdio` engine (`engine.api.hooks.cpp_openweight`)
    on explicit opt-in without disturbing live `symonstack.service`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logger = logging.getLogger(__name__)


def extract_prompt_text(request: dict[str, Any]) -> str:
    """Extract readable user prompt text from an OpenAI chat or completion request dict."""
    messages = request.get("messages")
    if isinstance(messages, list) and messages:
        for msg in reversed(messages):
            if not isinstance(msg, dict):
                continue
            if str(msg.get("role") or "").lower() != "user":
                continue
            content = msg.get("content")
            if isinstance(content, list):
                parts = [
                    str(part.get("text") or "")
                    for part in content
                    if isinstance(part, dict) and part.get("type") == "text"
                ]
                joined = " ".join(p for p in parts if p).strip()
                if joined:
                    return joined
            elif isinstance(content, str) and content.strip():
                return content.strip()
    prompt = request.get("prompt")
    if isinstance(prompt, str):
        return prompt.strip()
    if isinstance(prompt, list) and prompt:
        return " ".join(str(x) for x in prompt).strip()
    return ""


def make_chat_chunk(
    *,
    req_id: str,
    created: int,
    model_name: str,
    content: str | None = None,
    role: str | None = None,
    finish_reason: str | None = None,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one OpenAI-compatible `chat.completion.chunk` payload for Dynamo's Rust frontend."""
    delta: dict[str, Any] = {}
    if role is not None:
        delta["role"] = role
    if content is not None:
        delta["content"] = content
    chunk: dict[str, Any] = {
        "id": req_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model_name,
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "logprobs": None,
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        chunk["usage"] = usage
    return chunk


class SymonDynamoChatHandler:
    """Async generator handler registered on a Dynamo endpoint (`endpoint.serve_endpoint`)."""

    def __init__(self, *, model_name: str = "symon-27b", backend: str = "echo") -> None:
        self.model_name = model_name
        self.backend = backend

    async def generate(self, request: dict[str, Any], _context: Any = None) -> AsyncIterator[dict[str, Any]]:
        req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())
        if self.backend == "stdio":
            async for chunk in self._generate_stdio(request, req_id=req_id, created=created):
                yield chunk
            return
        async for chunk in self._generate_echo(request, req_id=req_id, created=created):
            yield chunk

    async def _generate_echo(
        self,
        request: dict[str, Any],
        *,
        req_id: str,
        created: int,
    ) -> AsyncIterator[dict[str, Any]]:
        prompt = extract_prompt_text(request) or "ping"
        reply_tokens = [
            "Symon ",
            "Dynamo ",
            "worker ",
            "active ",
            f"(model={self.model_name}, ",
            f"prompt_chars={len(prompt)}).",
        ]
        prompt_tokens = max(1, len(prompt) // 4)
        completion_tokens = len(reply_tokens)

        yield make_chat_chunk(
            req_id=req_id,
            created=created,
            model_name=self.model_name,
            role="assistant",
            content="",
        )
        for piece in reply_tokens:
            yield make_chat_chunk(
                req_id=req_id,
                created=created,
                model_name=self.model_name,
                content=piece,
            )
            await asyncio.sleep(0)

        yield make_chat_chunk(
            req_id=req_id,
            created=created,
            model_name=self.model_name,
            finish_reason="stop",
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        )

    async def _generate_stdio(
        self,
        request: dict[str, Any],
        *,
        req_id: str,
        created: int,
    ) -> AsyncIterator[dict[str, Any]]:
        from engine.api.hooks.cpp_openweight import cpp_chat_completion_stream

        loop = asyncio.get_running_loop()
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        def _pump() -> None:
            try:
                for raw in cpp_chat_completion_stream(dict(request)):
                    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
                    for line in text.splitlines():
                        s = line.strip()
                        if not s.startswith("data:"):
                            continue
                        body = s[5:].strip()
                        if body == "[DONE]":
                            continue
                        try:
                            obj = json.loads(body)
                        except json.JSONDecodeError:
                            continue
                        obj.setdefault("id", req_id)
                        obj.setdefault("created", created)
                        obj["model"] = self.model_name
                        loop.call_soon_threadsafe(q.put_nowait, obj)
            finally:
                loop.call_soon_threadsafe(q.put_nowait, None)

        fut = loop.run_in_executor(None, _pump)
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                yield item
        finally:
            await fut


async def run_symon_llm_worker(
    *,
    namespace: str = "symon",
    component: str = "llm",
    endpoint_name: str = "generate",
    model_name: str = "symon-27b",
    backend: str = "echo",
) -> None:
    """Register and serve the Symon LLM Decoder endpoint inside NVIDIA Dynamo."""
    from dynamo.llm import ModelInput, ModelType, WorkerType, register_model
    from dynamo.runtime import DistributedRuntime

    loop = asyncio.get_running_loop()
    discovery_backend = os.environ.get("DYN_DISCOVERY_BACKEND", "file")
    request_plane = os.environ.get("DYN_REQUEST_PLANE", "tcp")
    event_plane = os.environ.get("DYN_EVENT_PLANE", "zmq")

    runtime = DistributedRuntime(loop, discovery_backend, request_plane, event_plane=event_plane)
    endpoint = runtime.endpoint(f"{namespace}.{component}.{endpoint_name}")
    handler = SymonDynamoChatHandler(model_name=model_name, backend=backend)

    await register_model(
        ModelInput.Text,
        ModelType.Chat | ModelType.Completions,
        endpoint,
        model_name,
        model_name,
        worker_type=WorkerType.Aggregated,
        needs=[],
        skip_model_assets=True,
    )
    logger.info(
        "Registered Symon LLM worker model=%s endpoint=%s.%s.%s backend=%s",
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
    parser = argparse.ArgumentParser(description="Symon LLM Decoder worker for NVIDIA Dynamo")
    parser.add_argument("--namespace", default="symon")
    parser.add_argument("--component", default="llm")
    parser.add_argument("--endpoint", default="generate")
    parser.add_argument("--model-name", default="symon-27b")
    parser.add_argument("--backend", choices=("echo", "stdio"), default="echo")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import uvloop

    uvloop.install()
    try:
        asyncio.run(
            run_symon_llm_worker(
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
