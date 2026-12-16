#!/usr/bin/env python3
"""Verification suite for SymonStack <-> NVIDIA Dynamo integration.

Covers:
  - RTX 5070 Ti 4-partition VRAM budget math & 2 MiB CUDA VMM alignment
  - `engine/api/hooks/dynamo_hook.py` loopback guard, JSON & SSE streaming client
  - `engine/dynamo/{symon,encoder,diffusers}_worker.py` OpenAI wire contracts
  - Live isolated NVIDIA Dynamo Rust Frontend E2E test (when built in SymonBuilds/dynamo-build)
"""
from __future__ import annotations

import asyncio
import base64
import http.server
import json
import math
import os
import sys
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks import dynamo_hook  # noqa: E402
from engine.dynamo.diffusers_worker import (  # noqa: E402
    SymonDynamoDiffusersHandler,
    parse_size,
    render_deterministic_png,
)
from engine.dynamo.encoder_worker import (  # noqa: E402
    SymonDynamoEncoderHandler,
    deterministic_embed_vector,
    encode_fp32_base64,
)
from engine.dynamo.symon_worker import (  # noqa: E402
    SymonDynamoChatHandler,
    extract_prompt_text,
)
from engine.dynamo.vram_partitions import (  # noqa: E402
    DEFAULT_GMS_GRANULARITY_BYTES,
    RTX_5070TI_TOTAL_MIB,
    VramPartition,
    VramPartitionPlan,
    align_up_vmm,
    build_symon_5070ti_plan,
)


class _StubDynamoHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, _fmt: str, *_args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"status": "healthy"})
            return
        if self.path == "/v1/models":
            self._send_json(200, {"object": "list", "data": [{"id": "symon-27b"}]})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        if self.path == "/v1/chat/completions":
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(
                    b'data: {"choices":[{"index":0,"delta":{"content":"Hi "},"finish_reason":null}]}\n\n'
                )
                self.wfile.write(
                    b'data: {"choices":[{"index":0,"delta":{"content":"Symon"},"finish_reason":"stop"}]}\n\n'
                )
                self.wfile.write(b"data: [DONE]\n\n")
                return
            self._send_json(200, {"choices": [{"message": {"role": "assistant", "content": "ok"}}]})
            return
        if self.path == "/v1/embeddings":
            self._send_json(200, {"object": "list", "data": [{"index": 0, "embedding": [0.5, 0.5]}]})
            return
        if self.path == "/v1/images/generations":
            self._send_json(200, {"created": 1, "data": [{"b64_json": "iVBORw=="}]})
            return
        self._send_json(404, {"error": "not found"})

    def _send_json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class TestDynamoVramPlanAndWorkers(unittest.TestCase):
    def test_rtx_5070ti_four_partition_budget_and_vmm_alignment(self) -> None:
        plan = build_symon_5070ti_plan()
        self.assertEqual(plan.ceiling_mib, RTX_5070TI_TOTAL_MIB)
        self.assertEqual(plan.allocated_mib, RTX_5070TI_TOTAL_MIB)
        self.assertEqual(plan.unallocated_mib, 0)
        self.assertEqual(plan.get("encoder").budget_mib, 1536)
        self.assertEqual(plan.get("llm_decoder").budget_mib, 7680)
        self.assertEqual(plan.get("diffusers_decoder").budget_mib, 3584)
        self.assertEqual(plan.get("auxiliary_driver").budget_mib, 3503)

        self.assertEqual(align_up_vmm(0), 0)
        self.assertEqual(align_up_vmm(1), DEFAULT_GMS_GRANULARITY_BYTES)
        self.assertEqual(align_up_vmm(DEFAULT_GMS_GRANULARITY_BYTES), DEFAULT_GMS_GRANULARITY_BYTES)
        self.assertEqual(align_up_vmm(DEFAULT_GMS_GRANULARITY_BYTES + 1), 2 * DEFAULT_GMS_GRANULARITY_BYTES)

        # Exceeding ceiling must fail closed
        with self.assertRaises(ValueError):
            VramPartitionPlan(
                device_name="test",
                device_index=0,
                ceiling_mib=1024,
                vmm_granularity_bytes=DEFAULT_GMS_GRANULARITY_BYTES,
                partitions=(
                    VramPartition("a", "r", 600, "FP8", "a", "a.sock"),
                    VramPartition("b", "r", 600, "FP8", "b", "b.sock"),
                ),
            )

    def test_dynamo_hook_loopback_guard_and_streaming_client(self) -> None:
        with self.assertRaises(ValueError):
            dynamo_hook.dynamo_base_url("http://192.168.1.50:18088")
        with self.assertRaises(ValueError):
            dynamo_hook.dynamo_base_url("ftp://127.0.0.1:18088")
        self.assertEqual(dynamo_hook.dynamo_base_url("http://127.0.0.1:18088/"), "http://127.0.0.1:18088")

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StubDynamoHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}"
            self.assertTrue(dynamo_hook.dynamo_health(base_url=url)["up"])
            self.assertEqual(dynamo_hook.dynamo_models(base_url=url)["data"][0]["id"], "symon-27b")
            non_stream = dynamo_hook.dynamo_chat_completion({"model": "symon-27b", "messages": []}, base_url=url)
            self.assertEqual(non_stream["choices"][0]["message"]["content"], "ok")

            lines = list(dynamo_hook.dynamo_chat_completion_stream({"model": "symon-27b", "messages": []}, base_url=url))
            joined = b"".join(lines).decode("utf-8")
            self.assertIn("Hi ", joined)
            self.assertIn("Symon", joined)
            self.assertIn("[DONE]", joined)

            emb = dynamo_hook.dynamo_embeddings({"model": "symon-encoder-fp8", "input": "x"}, base_url=url)
            self.assertEqual(emb["data"][0]["embedding"], [0.5, 0.5])
            img = dynamo_hook.dynamo_images_generate({"model": "symon-diffusers-fp8", "prompt": "x"}, base_url=url)
            self.assertEqual(img["data"][0]["b64_json"], "iVBORw==")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_worker_handlers_emit_valid_openai_contracts(self) -> None:
        self.assertEqual(
            extract_prompt_text({"messages": [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]}),
            "hello",
        )

        async def _run_all():
            llm = SymonDynamoChatHandler(model_name="symon-27b", backend="echo")
            chat_chunks = [c async for c in llm.generate({"messages": [{"role": "user", "content": "Blackwell"}]})]
            self.assertGreaterEqual(len(chat_chunks), 3)
            self.assertEqual(chat_chunks[-1]["choices"][0]["finish_reason"], "stop")
            self.assertGreater(chat_chunks[-1]["usage"]["total_tokens"], 0)

            enc = SymonDynamoEncoderHandler(model_name="symon-encoder-fp8", dims=32)
            emb_chunks = [c async for c in enc.generate({"input": ["alpha", "beta"]})]
            self.assertEqual(len(emb_chunks), 1)
            self.assertEqual(len(emb_chunks[0]["data"]), 2)
            vec = emb_chunks[0]["data"][0]["embedding"]
            self.assertEqual(len(vec), 32)
            self.assertAlmostEqual(math.sqrt(sum(v * v for v in vec)), 1.0, places=3)
            self.assertTrue(len(encode_fp32_base64(deterministic_embed_vector("alpha", dims=32))) > 20)

            diff = SymonDynamoDiffusersHandler(model_name="symon-diffusers-fp8", backend="synthetic")
            img_chunks = [c async for c in diff.generate({"prompt": "crest", "size": "32x32", "n": 1})]
            self.assertEqual(len(img_chunks), 1)
            png_raw = base64.b64decode(img_chunks[0]["data"][0]["b64_json"])
            self.assertTrue(png_raw.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(parse_size("128x64"), (128, 64))
            self.assertTrue(render_deterministic_png("test", width=16, height=16).startswith(b"\x89PNG\r\n\x1a\n"))

        asyncio.run(_run_all())

    def test_live_isolated_dynamo_frontend_e2e_when_built(self) -> None:
        build_root = Path(os.environ.get("DYNAMO_BUILD_ROOT", "/home/google/SymonBuilds/dynamo-build"))
        wheels = list((build_root / "wheels").glob("ai_dynamo_runtime-*.whl"))
        if not wheels:
            self.skipTest("ai-dynamo-runtime wheel not built yet in SymonBuilds/dynamo-build/wheels")

        from scripts.dynamo_stack import run_smoke_e2e

        res = run_smoke_e2e(build_root=build_root, timeout=40.0)
        self.assertTrue(res["ok"], f"Live Dynamo E2E smoke failed: {res}")
        self.assertIn("symon-27b", res["models"])
        self.assertIn("symon-encoder-fp8", res["models"])
        self.assertIn("symon-diffusers-fp8", res["models"])
        self.assertIn("Symon Dynamo worker active", res["chat_stream"]["reply"])
        self.assertEqual(res["embeddings"]["dim"], 64)
        self.assertTrue(res["images"]["png_valid"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
