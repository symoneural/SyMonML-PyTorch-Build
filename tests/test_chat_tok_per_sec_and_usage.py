#!/usr/bin/env python3
"""CPU-only regression tests for streaming usage, tok/s accuracy, and /suggest history isolation.

Covers two real production bugs:
1. Unlimited owner/admin callers never set `billing.debited = True`, so `[DONE]` emitted a
   duplicate synthetic `usage` chunk that overwrote llama.cpp's real `predicted_per_second`
   with `completion_tokens / total_wall_time` (turning ~50 tok/s into 1.1 tok/s on cold loads)
   and double-counted MCP Phase-1 tokens.
2. `/suggest` turns that had `suggestState` cleared (or legacy localStorage turns without
   `suggestTurn: true`) leaked into the next chat turn's `messages` history sent to Symon 27B.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks import cpp_openweight  # noqa: E402
from engine.api.routes.chat_backends import _fallback_decode_tps, handle_cpp_backend  # noqa: E402
from engine.api.schemas import ChatCompletionRequest  # noqa: E402


class _FakeTicket:
    granted = True

    def wait_slice(self, timeout_sec: float = 1.0) -> bool:
        return True

    def snapshot(self) -> dict:
        return {}

    def release(self) -> None:
        return None


class _FakeQueueGuard:
    def enter(self, *args, **kwargs) -> _FakeTicket:
        return _FakeTicket()


class _FakeOwnerBilling:
    """Matches ChatBillingSession for an unlimited owner/admin: meter_user is None, debited stays False."""

    meter_user = None
    debited = False

    def __init__(self) -> None:
        self.settle_calls: list[tuple[int, str]] = []

    def settle(self, tokens: int, *, note: str = "") -> int | None:
        self.settle_calls.append((tokens, note))
        return None

    def release(self, reason: str = "") -> None:
        return None


class _FakeMeteredBilling:
    """Matches ChatBillingSession for a metered customer: settles once and returns remaining balance."""

    def __init__(self, balance: int = 10000) -> None:
        self.meter_user = {"id": 42, "email": "cust@example.test", "role": "customer"}
        self.debited = False
        self.balance = balance
        self.settle_calls: list[tuple[int, str]] = []

    def settle(self, tokens: int, *, note: str = "") -> int | None:
        if self.debited:
            return None
        self.settle_calls.append((tokens, note))
        self.balance = max(0, self.balance - int(tokens))
        self.debited = True
        return self.balance

    def release(self, reason: str = "") -> None:
        return None


def _collect_sse_chunks(streaming_resp) -> list[dict]:
    async def _drain() -> list[str]:
        parts: list[str] = []
        async for chunk in streaming_resp.body_iterator:
            parts.append(chunk.decode("utf-8") if isinstance(chunk, (bytes, bytearray)) else str(chunk))
        return parts

    raw = "".join(asyncio.run(_drain()))
    out: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            continue
        out.append(json.loads(payload))
    return out


class TestStreamingUsageAndTokPerSec(unittest.TestCase):
    def test_owner_stream_emits_single_usage_and_preserves_decode_tps_on_cold_load(self) -> None:
        """Owner/admin cold load (long TTFT) must preserve upstream tok_per_sec and never emit duplicate usage."""

        def fake_stream(_payload: dict):
            # Simulate a cold model load before first token arrives
            time.sleep(0.15)
            yield b'data: {"choices":[{"index":0,"delta":{"content":"Hello "},"finish_reason":null}]}\n\n'
            time.sleep(0.01)
            yield b'data: {"choices":[{"index":0,"delta":{"content":"world."},"finish_reason":null}]}\n\n'
            usage_chunk = {
                "id": "chatcmpl-test",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "symon-27b",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 810,
                    "completion_tokens": 18,
                    "total_tokens": 828,
                    "tok_per_sec": 50.8,
                },
            }
            yield f"data: {json.dumps(usage_chunk)}\n\n".encode("utf-8")
            yield b"data: [DONE]\n\n"

        def fake_mcp(active_payload: dict, **_kwargs) -> dict:
            return {
                "prepared_payload": active_payload,
                "telemetry": {
                    "candidates_count": 2,
                    "mcp_invoked": False,
                    "mcp_skipped": False,
                    "phase1_prompt_tokens": 100,
                    "phase1_completion_tokens": 10,
                },
                "tool_executions": [],
            }

        rt = SimpleNamespace(
            chat_queue_guard=_FakeQueueGuard(),
            cpp_chat_completion_stream=fake_stream,
            cpp_chat_completion=lambda p: {},
            run_model_controlled_mcp=fake_mcp,
            get_custom_mcp_service=lambda: None,
        )
        billing = _FakeOwnerBilling()
        req = ChatCompletionRequest(
            messages=[{"role": "user", "content": "explain compilation technique"}],
            stream=True,
        )

        recorded: list[dict] = []
        with mock.patch("engine.api.routes.chat_backends.record_turn", side_effect=recorded.append):
            resp = handle_cpp_backend(
                rt,
                req=req,
                user={"id": 1, "email": "owner@example.test", "role": "owner"},
                is_admin_caller=True,
                billing=billing,
                cpp_label="Symon 27B",
                prompt_est=20,
                last_user_raw="explain compilation technique",
                open_mcp_active=True,
                open_mcp_gw=SimpleNamespace(),
                mcp_privacy="standard",
            )
            chunks = _collect_sse_chunks(resp)

        usage_chunks = [c for c in chunks if c.get("usage")]
        self.assertEqual(len(usage_chunks), 1, f"Expected exactly 1 usage chunk, got {len(usage_chunks)}: {usage_chunks}")
        u = usage_chunks[0]["usage"]
        self.assertEqual(u["tok_per_sec"], 50.8)
        # Phase-1 MCP tokens must be added once, never double-counted on [DONE]
        self.assertEqual(u["prompt_tokens"], 910)
        self.assertEqual(u["completion_tokens"], 28)
        self.assertEqual(u["total_tokens"], 938)
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0]["tok_per_sec"], 50.8)

    def test_fallback_tps_excludes_cold_load_ttft(self) -> None:
        """When upstream omits tok_per_sec (or sends 0.0), fallback uses decode time, not total wall time."""

        def fake_stream_no_tps(_payload: dict):
            time.sleep(0.18)  # Cold load / prefill
            yield b'data: {"choices":[{"index":0,"delta":{"content":"Token1 "},"finish_reason":null}]}\n\n'
            time.sleep(0.03)  # Actual decode span for 18 tokens (~600 tok/s)
            yield b'data: {"choices":[{"index":0,"delta":{"content":"Token2"},"finish_reason":null}]}\n\n'
            usage_chunk = {
                "id": "chatcmpl-notps",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "symon-27b",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 500,
                    "completion_tokens": 18,
                    "total_tokens": 518,
                    "tok_per_sec": 0.0,
                },
            }
            yield f"data: {json.dumps(usage_chunk)}\n\n".encode("utf-8")
            yield b"data: [DONE]\n\n"

        rt = SimpleNamespace(
            chat_queue_guard=_FakeQueueGuard(),
            cpp_chat_completion_stream=fake_stream_no_tps,
            cpp_chat_completion=lambda p: {},
            get_custom_mcp_service=lambda: None,
        )
        billing = _FakeOwnerBilling()
        req = ChatCompletionRequest(messages=[{"role": "user", "content": "hi"}], stream=True)

        with mock.patch("engine.api.routes.chat_backends.record_turn"):
            resp = handle_cpp_backend(
                rt,
                req=req,
                user={"id": 1, "email": "owner@example.test", "role": "owner"},
                is_admin_caller=True,
                billing=billing,
                cpp_label="Symon 27B",
                prompt_est=10,
                last_user_raw="hi",
                open_mcp_active=False,
                open_mcp_gw=SimpleNamespace(),
                mcp_privacy="standard",
            )
            chunks = _collect_sse_chunks(resp)

        usage_chunks = [c for c in chunks if c.get("usage")]
        self.assertEqual(len(usage_chunks), 1)
        # Total wall time >= 0.21s -> total-time tps would be <= 85; decode-only tps (~18 / 0.03s) is >> 150
        self.assertGreater(usage_chunks[0]["usage"]["tok_per_sec"], 150.0)

    def test_fallback_decode_tps_helper_math(self) -> None:
        # Exact reproduction of Garrett's 17:00:56Z turn: 15.5185s cold load + 0.3545s decode for 18 tokens
        tps = _fallback_decode_tps(18, now=115.873, stream_t0=100.0, first_token_t=115.5185)
        self.assertAlmostEqual(tps, 50.8, places=1)
        # Single-token turn falls back safely without divide-by-zero
        tps_one = _fallback_decode_tps(1, now=101.0, stream_t0=100.0, first_token_t=101.0)
        self.assertEqual(tps_one, 1.0)

    def test_metered_customer_settles_once_and_keeps_upstream_tps(self) -> None:
        def fake_stream(_payload: dict):
            yield b'data: {"choices":[{"index":0,"delta":{"content":"Answer"},"finish_reason":null}]}\n\n'
            usage_chunk = {
                "id": "chatcmpl-cust",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "symon-27b",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150, "tok_per_sec": 49.04},
            }
            yield f"data: {json.dumps(usage_chunk)}\n\n".encode("utf-8")
            yield b"data: [DONE]\n\n"

        rt = SimpleNamespace(
            chat_queue_guard=_FakeQueueGuard(),
            cpp_chat_completion_stream=fake_stream,
            cpp_chat_completion=lambda p: {},
            get_custom_mcp_service=lambda: None,
        )
        billing = _FakeMeteredBilling(balance=5000)
        req = ChatCompletionRequest(messages=[{"role": "user", "content": "hi"}], stream=True)

        with mock.patch("engine.api.routes.chat_backends.record_turn"):
            resp = handle_cpp_backend(
                rt,
                req=req,
                user=billing.meter_user,
                is_admin_caller=False,
                billing=billing,
                cpp_label="Symon 27B",
                prompt_est=10,
                last_user_raw="hi",
                open_mcp_active=False,
                open_mcp_gw=SimpleNamespace(),
                mcp_privacy="standard",
            )
            chunks = _collect_sse_chunks(resp)

        usage_chunks = [c for c in chunks if c.get("usage")]
        self.assertEqual(len(usage_chunks), 1)
        self.assertEqual(usage_chunks[0]["usage"]["tok_per_sec"], 49.04)
        self.assertEqual(usage_chunks[0]["usage"]["remaining_tokens"], 4850)
        self.assertEqual(len(billing.settle_calls), 1)

    def test_openweight_stream_omits_zero_tps_and_keeps_positive_predicted_per_second(self) -> None:
        class _FakeStdio:
            def __init__(self, lines: list[bytes]) -> None:
                self._lines = lines

            def stream_sse(self, _op: str, _body: dict, timeout: float = 180.0):
                yield from self._lines

        with_timings = [
            b'data: {"choices":[{"index":0,"delta":{"content":"Ok"}}]}\n\n',
            b'data: {"choices":[],"usage":{"prompt_tokens":50,"completion_tokens":10},"timings":{"predicted_per_second":49.31}}\n\n',
            b"data: [DONE]\n\n",
        ]
        without_timings = [
            b'data: {"choices":[{"index":0,"delta":{"content":"Ok"}}]}\n\n',
            b'data: {"choices":[],"usage":{"prompt_tokens":50,"completion_tokens":10}}\n\n',
            b"data: [DONE]\n\n",
        ]

        with mock.patch.object(cpp_openweight, "_use_stdio_inference", return_value=True):
            with mock.patch.object(cpp_openweight, "get_stdio_engine", return_value=_FakeStdio(with_timings)):
                ev_ok = [
                    json.loads(line.decode("utf-8")[5:].strip())
                    for line in cpp_openweight._openweight_chat_completion_stream({"messages": [{"role": "user", "content": "hi"}]})
                    if line.startswith(b"data: {")
                ]
            self.assertEqual(ev_ok[-1]["usage"]["tok_per_sec"], 49.31)

            with mock.patch.object(cpp_openweight, "get_stdio_engine", return_value=_FakeStdio(without_timings)):
                ev_no = [
                    json.loads(line.decode("utf-8")[5:].strip())
                    for line in cpp_openweight._openweight_chat_completion_stream({"messages": [{"role": "user", "content": "hi"}]})
                    if line.startswith(b"data: {")
                ]
            self.assertNotIn("tok_per_sec", ev_no[-1]["usage"])


class TestChatStorageSuggestFilter(unittest.TestCase):
    def test_filter_strips_new_and_legacy_suggest_turns_from_model_history(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        storage_js = (REPO_ROOT / "portal" / "web" / "src" / "utils" / "chatStorage.js").resolve()
        script = f"""
import assert from "node:assert/strict";
import {{ filterNonSuggestMessages, isSuggestFlowTurn }} from "{storage_js.as_uri()}";

// Exact reconstruction of Garrett's legacy localStorage thread (before suggestTurn existed)
// where suggestState was cleared on prior confirm turns and user messages were untagged:
const legacyThread = [
  {{ role: "user", content: "What is CUDA?" }},
  {{ role: "assistant", content: "CUDA is NVIDIA's parallel computing platform." }},
  {{ role: "assistant", content: "What would you like to suggest?", meta: "0 tokens · /suggest" }},
  {{ role: "user", content: "explain compilation technique" }},
  {{ role: "assistant", content: "I organized this under General Feedback (0 tokens)...", meta: "0 tokens · awaiting confirmation" }},
  {{ role: "user", content: "hello" }},
  {{ role: "assistant", content: "I organized this under General Feedback (0 tokens)...", meta: "0 tokens · awaiting confirmation" }},
  {{ role: "user", content: "confirm" }},
  {{ role: "assistant", content: "Submitted SUG-0007 (General Feedback)...", meta: "0 tokens · feedback submitted", suggestState: {{ mode: "submitted" }}, suggestTicketRef: "SUG-0007" }},
  {{ role: "user", content: "Explain compilation technique in C++" }},
];

const cleanedLegacy = filterNonSuggestMessages(legacyThread);
assert.deepEqual(
  cleanedLegacy.map((m) => [m.role, m.content]),
  [
    ["user", "What is CUDA?"],
    ["assistant", "CUDA is NVIDIA's parallel computing platform."],
    ["user", "Explain compilation technique in C++"],
  ]
);

// New tagged /suggest turns (including cancelled prompt) must never leak into model history
const newThread = [
  {{ role: "user", content: "Normal question" }},
  {{ role: "assistant", content: "Normal answer" }},
  {{ role: "assistant", content: "What would you like to suggest?", suggestTurn: true, suggestState: {{ mode: "resolved" }} }},
  {{ role: "user", content: "cancel", suggestTurn: true }},
  {{ role: "assistant", content: "Suggestion cancelled", suggestTurn: true, suggestState: {{ mode: "cancelled" }} }},
  {{ role: "user", content: "Follow-up question" }},
];
const cleanedNew = filterNonSuggestMessages(newThread);
assert.deepEqual(
  cleanedNew.map((m) => [m.role, m.content]),
  [
    ["user", "Normal question"],
    ["assistant", "Normal answer"],
    ["user", "Follow-up question"],
  ]
);

// A normal user message right before a /suggest prompt greeting must NOT be dropped
const promptAfterUser = [
  {{ role: "user", content: "Unanswered normal prompt" }},
  {{ role: "assistant", content: "What would you like to suggest?", suggestTurn: true, suggestState: {{ mode: "prompt" }}, meta: "0 tokens · /suggest" }},
];
assert.equal(isSuggestFlowTurn(promptAfterUser, 0), false);
assert.equal(isSuggestFlowTurn(promptAfterUser, 1), true);
console.log("JS_FILTER_OK");
"""
        proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        self.assertIn("JS_FILTER_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
