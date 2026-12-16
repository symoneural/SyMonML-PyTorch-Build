#!/usr/bin/env python3
"""CPU-only verification for optional SYMON_NVTX markers across Python engine & symon_stdio.cpp."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks import nvtx_markers  # noqa: E402
from engine.api.hooks.open_mcp_gateway import OpenMcpGateway  # noqa: E402
from engine.api.hooks.open_mcp_orchestrator import run_model_controlled_mcp  # noqa: E402
from engine.api.routes.chat_backends import handle_cpp_backend  # noqa: E402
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


class _FakeBilling:
    debited = False
    meter_user = None
    reservation_id = ""

    def settle(self, tokens: int, note: str = "") -> int | None:
        self.debited = True
        return None

    def release(self, reason: str = "") -> None:
        return None


class NvtxMarkersTests(unittest.TestCase):
    def tearDown(self) -> None:
        os.environ.pop("SYMON_NVTX", None)
        nvtx_markers.refresh_from_env()

    def test_disabled_by_default_zero_ffi_and_singleton_noop(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SYMON_NVTX", None)
            self.assertFalse(nvtx_markers.refresh_from_env())
            with mock.patch("ctypes.CDLL") as cdll_mock:
                cm1 = nvtx_markers.nvtx_range("symon.prefill")
                cm2 = nvtx_markers.nvtx_range("symon.decode")
                self.assertIs(cm1, cm2)
                with cm1:
                    self.assertFalse(nvtx_markers.nvtx_push("symon.tool_selection"))
                    nvtx_markers.nvtx_mark("symon.first_token")
                    nvtx_markers.nvtx_pop()
                cdll_mock.assert_not_called()

    def test_enabled_native_cpu_library_push_pop_mark(self) -> None:
        with mock.patch.dict(os.environ, {"SYMON_NVTX": "1"}):
            self.assertTrue(nvtx_markers.refresh_from_env())
            with nvtx_markers.nvtx_range("symon.test_native_range"):
                nvtx_markers.nvtx_mark("symon.test_native_mark")
            self.assertTrue(nvtx_markers.is_enabled())

    def test_tool_selection_and_tool_calls_emit_balanced_ranges(self) -> None:
        events: list[tuple[str, str]] = []
        nvtx_markers.set_backend_for_tests(
            lambda n: events.append(("push", n)),
            lambda: events.append(("pop", "")),
            lambda n: events.append(("mark", n)),
            enabled=True,
        )

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        gw = OpenMcpGateway(
            registry_path=Path(tmp.name) / "registry.json",
            cache_db_path=Path(tmp.name) / "cache.sqlite3",
        )
        # Ensure wikipedia_public_mcp is enabled & avoid real network
        gw._servers["wikipedia_public_mcp"]["enabled"] = True
        gw._tools_cache["wikipedia_public_mcp"] = [
            {"name": "wikipedia_search_articles", "description": "Search Wikipedia", "params": ["query"], "required": ["query"]}
        ]

        def fake_raw_rpc(srv, method, params=None, timeout=None):
            return {"content": [{"type": "text", "text": "Basel problem = pi^2/6"}]}

        def fake_llm(_req):
            return {
                "choices": [
                    {
                        "message": {
                            "content": (
                                '<tool_call>{"server_id":"symon_app_ravencalc","tool_name":"ravencalc_compute",'
                                '"arguments":{"operation":"differentiate","expression":"x**2"}}</tool_call>'
                                '<tool_call>{"server_id":"wikipedia_public_mcp","tool_name":"wikipedia_search_articles",'
                                '"arguments":{"query":"Basel problem"}}</tool_call>'
                            )
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 120, "completion_tokens": 35},
            }

        with mock.patch.object(gw, "_raw_rpc", side_effect=fake_raw_rpc):
            res = run_model_controlled_mcp(
                {"messages": [{"role": "user", "content": "Differentiate x^2 and look up the Basel problem on Wikipedia"}]},
                llm_complete_fn=fake_llm,
                gateway=gw,
                force_check=True,
            )

        self.assertTrue(res["handled_by_mcp"])
        pushes = [name for kind, name in events if kind == "push"]
        pops = [kind for kind, _ in events if kind == "pop"]
        self.assertEqual(len(pushes), len(pops), f"Unbalanced NVTX stack: {events}")
        self.assertIn("symon.tool_selection", pushes)
        self.assertIn("symon.tool_call:symon_app_ravencalc::ravencalc_compute", pushes)
        self.assertIn("symon.tool_call:wikipedia_public_mcp::wikipedia_search_articles", pushes)

    def test_streaming_chat_emits_prefill_first_token_decode_in_order(self) -> None:
        events: list[tuple[str, str]] = []
        nvtx_markers.set_backend_for_tests(
            lambda n: events.append(("push", n)),
            lambda: events.append(("pop", "")),
            lambda n: events.append(("mark", n)),
            enabled=True,
        )

        def fake_stream(_payload):
            yield b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{"content":" world"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":2}}\n\n'
            yield b"data: [DONE]\n\n"

        rt = SimpleNamespace(
            chat_queue_guard=_FakeQueueGuard(),
            cpp_chat_completion_stream=fake_stream,
            cpp_chat_completion=lambda p: {},
            run_model_controlled_mcp=lambda *a, **kw: {},
            get_custom_mcp_service=lambda: None,
        )
        req = ChatCompletionRequest(messages=[{"role": "user", "content": "hi"}], stream=True)
        resp = handle_cpp_backend(
            rt,
            req=req,
            user=None,
            is_admin_caller=True,
            billing=_FakeBilling(),
            cpp_label="Symon 27B",
            prompt_est=10,
            last_user_raw="hi",
            open_mcp_active=False,
            open_mcp_gw=None,
            mcp_privacy="standard",
        )

        async def _drain() -> list[str]:
            out = []
            async for chunk in resp.body_iterator:
                out.append(chunk.decode() if isinstance(chunk, bytes) else str(chunk))
            return out

        with mock.patch("engine.api.routes.chat_backends.record_turn"):
            chunks = asyncio.run(_drain())

        self.assertTrue(any("Hello" in c for c in chunks))
        self.assertEqual(
            events,
            [
                ("push", "symon.prefill"),
                ("pop", ""),
                ("mark", "symon.first_token"),
                ("push", "symon.first_token"),
                ("pop", ""),
                ("push", "symon.decode"),
                ("pop", ""),
            ],
        )

    def test_streaming_error_still_pops_prefill_range(self) -> None:
        events: list[tuple[str, str]] = []
        nvtx_markers.set_backend_for_tests(
            lambda n: events.append(("push", n)),
            lambda: events.append(("pop", "")),
            lambda n: events.append(("mark", n)),
            enabled=True,
        )

        def exploding_stream(_payload):
            raise RuntimeError("boom during prefill")
            yield b""  # pragma: no cover

        rt = SimpleNamespace(
            chat_queue_guard=_FakeQueueGuard(),
            cpp_chat_completion_stream=exploding_stream,
            cpp_chat_completion=lambda p: {},
            run_model_controlled_mcp=lambda *a, **kw: {},
            get_custom_mcp_service=lambda: None,
        )
        req = ChatCompletionRequest(messages=[{"role": "user", "content": "hi"}], stream=True)
        resp = handle_cpp_backend(
            rt,
            req=req,
            user=None,
            is_admin_caller=True,
            billing=_FakeBilling(),
            cpp_label="Symon 27B",
            prompt_est=10,
            last_user_raw="hi",
            open_mcp_active=False,
            open_mcp_gw=None,
            mcp_privacy="standard",
        )

        async def _drain() -> None:
            async for _ in resp.body_iterator:
                pass

        with mock.patch("engine.api.routes.chat_backends.record_turn"):
            asyncio.run(_drain())

        self.assertEqual(events, [("push", "symon.prefill"), ("pop", "")])

    def test_cpp_symon_stdio_and_build_script_contracts(self) -> None:
        src = (REPO_ROOT / "engine" / "cpp" / "symon_stdio.cpp").read_text(encoding="utf-8")
        for token in (
            "SYMON_NVTX",
            "nvtx3/nvToolsExt.h",
            "symon_stdio.prefill",
            "symon_stdio.first_token",
            "symon_stdio.decode",
            "symon_stdio.prefill_decode",
        ):
            self.assertIn(token, src)
        script = REPO_ROOT / "engine" / "cpp" / "build_symon_stdio.sh"
        proc = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
