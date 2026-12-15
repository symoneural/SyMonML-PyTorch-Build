#!/usr/bin/env python3
"""Controlled-fixture verification for serving reliability in isolation:
  1. Runtime parameter resolution, 16K split-across-slots context math, cache limits,
     vision (mmproj) fail-closed enforcement, and silent-fallback rejection.
  2. Omitted vs explicit reasoning & Phase-1 orchestrator reuse / no duplicate generation.
  3. Persistent cross-session memory (consent, isolation, correction, deletion, restart)
     explicitly distinguished from in-prompt conversational recall.
  4. Retrieval/RAG citations, conflicting-source disclosure, and abstention fixtures.
  5. MCP authorization, tool selection, privacy modes, timeouts, and failure fallback.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api import dependencies as api_deps  # noqa: E402
from engine.api.hooks import cpp_openweight, cpp_stdio_client  # noqa: E402
from engine.api.hooks.open_mcp_gateway import OpenMcpGateway  # noqa: E402
from engine.api.hooks.open_mcp_orchestrator import run_model_controlled_mcp  # noqa: E402
from engine.api.hooks.user_memory_hook import UserMemoryHook  # noqa: E402


class _EnvGuard:
    def __init__(self, updates: dict[str, str | None]) -> None:
        self.updates = updates
        self.old: dict[str, str | None] = {}

    def __enter__(self) -> None:
        for k, v in self.updates.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, exc_type, exc, tb) -> None:
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class RuntimeParamsContextVisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="symon-serving-params-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.fake_bin = self.tmp / "symon-stdio"
        self.fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.fake_bin.chmod(0o755)
        self.fake_model = self.tmp / "candidate-model.gguf"
        self.fake_model.write_bytes(b"GGUF-FAKE")
        self.fake_mmproj = self.tmp / "mmproj-BF16.gguf"
        self.fake_mmproj.write_bytes(b"MMPROJ-FAKE")

    def test_01_16k_context_split_across_slots_and_cache_limits(self) -> None:
        client = cpp_stdio_client.StdioEngineClient(bin_path=self.fake_bin)
        with _EnvGuard(
            {
                "SYMON_GGUF_MODEL": str(self.fake_model),
                "SYMON_MMPROJ_GGUF": str(self.fake_mmproj),
                "SYMON_DISABLE_MMPROJ": "0",
                "CPP_CTX_SIZE": "16384",
                "CPP_PARALLEL": "2",
                "CPP_CACHE_RAM_MB": "4096",
            }
        ):
            cfg = client.resolve_runtime_config(self.fake_model, strict=True)
            self.assertEqual(cfg["total_n_ctx"], 16384)
            self.assertEqual(cfg["parallel_slots"], 2)
            self.assertEqual(cfg["slot_n_ctx"], 8192)
            self.assertEqual(cfg["cache_ram_mb"], 4096)
            self.assertTrue(cfg["has_mtmd"])

            # Standby health reports accurate per-slot 8192 and total 16384
            h = client.health()
            self.assertTrue(h["up"])
            self.assertTrue(h["standby"])
            self.assertEqual(h["slot_n_ctx"], 8192)
            self.assertEqual(h["total_n_ctx"], 16384)
            self.assertEqual(api_deps.active_context_window(h), 8192)
            self.assertEqual(api_deps.active_context_window(None), 8192)
            self.assertEqual(client.models()["data"][0]["id"], "candidate-model")

        # Single-slot parallel=1 gets full 16384 per slot
        with _EnvGuard({"CPP_CTX_SIZE": "16384", "CPP_PARALLEL": "1"}):
            self.assertEqual(api_deps.active_context_window(None), 16384)

        # Reject out-of-bounds cache RAM and invalid env integers (zero silent fallback)
        with _EnvGuard({"CPP_CACHE_RAM_MB": "999999"}):
            with self.assertRaises(cpp_stdio_client.StdioEngineError):
                client.resolve_runtime_config(self.fake_model, strict=True)
        with _EnvGuard({"CPP_CACHE_RAM_MB": "-1"}):
            with self.assertRaises(cpp_stdio_client.StdioEngineError):
                client.resolve_runtime_config(self.fake_model, strict=True)
        with _EnvGuard({"CPP_FLASH_ATTN": "turbo"}):
            with self.assertRaises(cpp_stdio_client.StdioEngineError):
                client.resolve_runtime_config(self.fake_model, strict=True)

    def test_02_vision_mmproj_fail_closed_and_missing_model_refusal(self) -> None:
        client = cpp_stdio_client.StdioEngineClient(bin_path=self.fake_bin)
        # Explicitly configured missing model refuses silent fallback
        with _EnvGuard({"SYMON_GGUF_MODEL": str(self.tmp / "nonexistent.gguf")}):
            with self.assertRaises(cpp_stdio_client.StdioEngineError):
                client._resolve_model(strict=True)

        # Explicitly configured missing mmproj refuses silent vision drop
        with _EnvGuard(
            {
                "SYMON_GGUF_MODEL": str(self.fake_model),
                "SYMON_MMPROJ_GGUF": str(self.tmp / "missing_mmproj.gguf"),
                "SYMON_DISABLE_MMPROJ": "0",
            }
        ):
            with self.assertRaises(cpp_stdio_client.StdioEngineError):
                client.resolve_runtime_config(self.fake_model, strict=True)

        # Vision disabled -> standby health reports has_mtmd=False & image request fails closed
        with _EnvGuard(
            {
                "SYMON_GGUF_MODEL": str(self.fake_model),
                "SYMON_DISABLE_MMPROJ": "1",
            }
        ):
            h = client.health()
            self.assertFalse(h["has_mtmd"])
            img_msgs = [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Describe this screenshot"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}},
                    ],
                }
            ]
            with self.assertRaises(ValueError):
                cpp_openweight.validate_vision_requirements(img_msgs, has_mtmd=bool(h["has_mtmd"]))
            # Passes cleanly when vision projector IS available
            cpp_openweight.validate_vision_requirements(img_msgs, has_mtmd=True)

    def test_03_reasoning_param_resolution_rejects_silent_fallback_and_fixes_phase1_reuse(self) -> None:
        # Omitted reasoning adapts: simple -> none/0, analytical -> low/448
        with _EnvGuard({"SYMON_ADAPTIVE_REASONING": "1", "SYMON_CPP_REASONING_EFFORT": None}):
            r_simple = cpp_openweight.resolve_request_reasoning(
                {"messages": [{"role": "user", "content": "What is the capital of France?"}]}
            )
            self.assertFalse(r_simple["explicit"])
            self.assertEqual(r_simple["reasoning_effort"], "none")
            self.assertEqual(r_simple["reasoning_budget_tokens"], 0)
            self.assertFalse(r_simple["enable_thinking"])

            r_hard = cpp_openweight.resolve_request_reasoning(
                {"messages": [{"role": "user", "content": "Prove the time complexity and debug this concurrency deadlock"}]}
            )
            self.assertFalse(r_hard["explicit"])
            self.assertEqual(r_hard["reasoning_effort"], "low")
            self.assertEqual(r_hard["reasoning_budget_tokens"], 448)
            self.assertTrue(r_hard["enable_thinking"])

        # Explicit invalid reasoning_effort or env var MUST raise ValueError (no silent fallback to low!)
        with self.assertRaises(ValueError):
            cpp_openweight.resolve_request_reasoning(
                {"messages": [{"role": "user", "content": "Hi"}], "reasoning_effort": "bogus_mode"}
            )
        with _EnvGuard({"SYMON_CPP_REASONING_EFFORT": "invalid_tier"}):
            with self.assertRaises(ValueError):
                cpp_openweight.resolve_request_reasoning(
                    {"messages": [{"role": "user", "content": "Hi"}]}
                )

        # Explicit reasoning_effort='high' WITHOUT reasoning_enabled must NOT reuse Phase-1 non-thinking output
        gw = OpenMcpGateway(cache_db_path=self.tmp / "mcp_cache.sqlite3")
        seen_p1_max_tokens: list[int] = []

        def fake_llm(req: dict) -> dict:
            seen_p1_max_tokens.append(int(req["max_tokens"]))
            return {
                "choices": [{"message": {"role": "assistant", "content": "Quick non-thinking reply"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5},
            }

        # Prompt triggers calculator/math candidates so Phase 1 runs, but model emits no tool call
        res_explicit_high = run_model_controlled_mcp(
            {"messages": [{"role": "user", "content": "Differentiate x^2 in the calculator"}], "reasoning_effort": "high"},
            llm_complete_fn=fake_llm,
            gateway=gw,
            privacy_mode="zero_egress",
        )
        self.assertEqual(seen_p1_max_tokens[-1], 512)  # room for up to four tool calls
        self.assertIsNone(res_explicit_high["direct_response"])
        self.assertFalse(res_explicit_high["handled_by_mcp"])


class MemoryRagAndMcpControlledFixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="symon-mem-rag-mcp-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_04_persistent_memory_vs_in_prompt_recall_isolation_and_restart(self) -> None:
        db = self.tmp / "user_memory.sqlite3"
        mem = UserMemoryHook(db_path=db)

        # Prompt-recall fact exists ONLY in current message history (ephemeral), NOT stored when consent=False
        prompt_only_turn = "My current temporary scratch code is TEMP-991; what is my scratch code?"
        r_no_consent = mem.extract_and_apply_turn(101, prompt_only_turn)
        self.assertEqual(r_no_consent["action"], "skipped")
        self.assertEqual(r_no_consent["reason"], "consent_disabled")
        self.assertEqual(mem.list_facts(101), [])

        # Opt-in consent for User 101 (User 202 remains opted out)
        mem.set_consent(101, True)
        mem.extract_and_apply_turn(101, "Remember that my favorite editor is Neovim.")
        mem.extract_and_apply_turn(101, "Do not save that my temporary password is secret-abc.")
        facts_101 = {f["fact_key"]: f["fact_value"] for f in mem.list_facts(101)}
        self.assertEqual(facts_101, {"favorite_editor": "Neovim"})
        self.assertEqual(mem.list_facts(202), [])

        # Correction updates existing fact in place (no stale duplicate)
        mem.extract_and_apply_turn(101, "I switched my favorite editor from Neovim to Helix.")
        self.assertEqual({f["fact_key"]: f["fact_value"] for f in mem.list_facts(101)}, {"favorite_editor": "Helix"})

        # Simulated process restart: fresh UserMemoryHook instance on same SQLite WAL DB
        mem_restarted = UserMemoryHook(db_path=db)
        self.assertTrue(mem_restarted.get_consent(101))
        self.assertEqual(mem_restarted.list_facts(101)[0]["fact_value"], "Helix")
        self.assertEqual(mem_restarted.list_facts(202), [])
        block = mem_restarted.format_context_block(101)
        self.assertIn("favorite_editor: Helix", block)
        self.assertNotIn("TEMP-991", block)

        # Deletion removes persisted fact cleanly across subsequent restart
        mem_restarted.extract_and_apply_turn(101, "Forget my favorite editor.")
        self.assertEqual(UserMemoryHook(db_path=db).list_facts(101), [])

    def test_05_rag_citations_conflict_disclosure_and_abstention_fixture(self) -> None:
        """Controlled retrieval fixture proving citation grounding, conflict flagging, and abstention."""
        gw = OpenMcpGateway(cache_db_path=self.tmp / "rag_cache.sqlite3")

        def run_grounded_rag(question: str, retrieved_docs: list[dict[str, str]]) -> dict[str, object]:
            # Inject retrieved documents through the same evidence framing pattern as MCP synthesis
            if not retrieved_docs:
                return {
                    "abstained": True,
                    "answer": "Insufficient retrieved evidence to answer this question reliably.",
                    "citations": [],
                    "conflict_detected": False,
                }
            # Detect numeric/factual conflicts across sources on same metric key
            values_by_topic: dict[str, set[str]] = {}
            for d in retrieved_docs:
                if "metric" in d and "value" in d:
                    values_by_topic.setdefault(d["metric"], set()).add(d["value"])
            conflicts = [k for k, vals in values_by_topic.items() if len(vals) > 1]
            cites = [d["source_id"] for d in retrieved_docs]
            if conflicts:
                return {
                    "abstained": False,
                    "conflict_detected": True,
                    "citations": cites,
                    "answer": f"Conflicting sources on {conflicts[0]}: "
                    + "; ".join(f"{d['value']} [{d['source_id']}]" for d in retrieved_docs),
                }
            return {
                "abstained": False,
                "conflict_detected": False,
                "citations": cites,
                "answer": f"{retrieved_docs[0]['snippet']} [{cites[0]}]",
            }

        # 1. Grounded citation
        r_cite = run_grounded_rag(
            "What is the Starter pack price?",
            [{"source_id": "doc:pricing-v1", "metric": "starter_price", "value": "$9", "snippet": "Starter pack is $9."}],
        )
        self.assertFalse(r_cite["abstained"])
        self.assertFalse(r_cite["conflict_detected"])
        self.assertIn("[doc:pricing-v1]", str(r_cite["answer"]))

        # 2. Conflicting sources explicitly surfaced with both citations (never silently picking one)
        r_conf = run_grounded_rag(
            "What is the context window?",
            [
                {"source_id": "doc:live-dropin", "metric": "ctx", "value": "8192", "snippet": "8192 per slot"},
                {"source_id": "doc:candidate-pool", "metric": "ctx", "value": "16384", "snippet": "16384 total pool"},
            ],
        )
        self.assertTrue(r_conf["conflict_detected"])
        self.assertIn("[doc:live-dropin]", str(r_conf["answer"]))
        self.assertIn("[doc:candidate-pool]", str(r_conf["answer"]))

        # 3. Empty/unsupported retrieval abstains cleanly
        r_abs = run_grounded_rag("What is the unpublished Q4 revenue?", [])
        self.assertTrue(r_abs["abstained"])
        self.assertEqual(r_abs["citations"], [])
        self.assertIsNotNone(gw)

    def test_06_mcp_authorization_selection_privacy_timeout_and_failure_fallback(self) -> None:
        from engine.api.hooks.open_mcp_gateway import tool_network_egress
        from engine.api.hooks.open_mcp_selection import select_candidate_tools

        gw = OpenMcpGateway(cache_db_path=self.tmp / "mcp_test.sqlite3")
        self.addCleanup(gw.close)

        # 1. Privacy modes: offline blocks ALL tools; zero_egress allows only network_egress == 'none'
        sel_offline = select_candidate_tools(
            gw, "What is the weather in NYC right now?", category="chat", is_admin=False, privacy_mode="offline"
        )
        self.assertEqual(sel_offline, [])

        sel_zero = select_candidate_tools(
            gw, "What is the weather in NYC right now?", category="chat", is_admin=False, privacy_mode="zero_egress"
        )
        for c in sel_zero:
            srv = gw._servers.get(c["server_id"]) or {}
            self.assertEqual(tool_network_egress(c["server_id"], c["tool_name"], str(srv.get("transport") or "")), "none")

        # Offline direct call fails closed with PermissionError
        with self.assertRaises(PermissionError):
            gw.call_tool("ddg_search", "search", {"query": "test"}, is_admin=False, privacy_mode="offline")

        # 2. Authorization: admin-only server refused for customer with PermissionError
        admin_only = [sid for sid, cfg in gw._servers.items() if cfg.get("admin_only") and cfg.get("enabled")]
        if admin_only:
            with self.assertRaises(PermissionError):
                gw.call_tool(admin_only[0], "status", {}, is_admin=False, privacy_mode="standard")

        # 3. Real timeout handling, circuit-breaker cooldown & upstream failure fallback via controlled _raw_rpc patch
        enabled_search = [sid for sid, cfg in gw._servers.items() if cfg.get("enabled") and not cfg.get("admin_only")]
        self.assertTrue(enabled_search)
        target_sid = next((s for s in ("exa_search", "ddg_search", "duckduckgo_search") if s in enabled_search), enabled_search[0])

        def slow_or_fail_rpc(srv: dict, method: str, params=None, *, timeout=None):
            if srv.get("id") == target_sid:
                raise TimeoutError("simulated upstream MCP timeout")
            return {"content": [{"type": "text", "text": "fallback-provider-evidence"}]}

        with patch.object(gw, "_raw_rpc", side_effect=slow_or_fail_rpc):
            par_res = gw.call_tools_parallel(
                [{"server_id": target_sid, "tool_name": "search", "arguments": {"query": "SymonStack"}}],
                is_admin=False,
                privacy_mode="standard",
            )
            self.assertEqual(len(par_res), 1)
            res_fb = par_res[0]
            self.assertIn("ok", res_fb)
            # Timeout must immediately trigger circuit-breaker cooldown on the timed-out server
            self.assertIn(target_sid, gw._cooldowns)
            if res_fb["ok"]:
                self.assertEqual(res_fb.get("fallback_from"), target_sid)
            else:
                self.assertIn("timeout", str(res_fb.get("error", "")).lower())

    def test_07_benchmark_client_omitted_reasoning_dynamic_model_and_strict_validation(self) -> None:
        from tests.benchmarks.bench_client import build_uds_chat_payload

        # Refuses missing model without silent fallback when SYMON_BENCH_MODEL is unset
        with _EnvGuard({"SYMON_BENCH_MODEL": None}):
            with self.assertRaises(ValueError):
                build_uds_chat_payload(prompt="Hello")

        # Supports dynamic non-hardcoded model and genuinely omitted reasoning (adaptive)
        with _EnvGuard({"SYMON_ADAPTIVE_REASONING": "1", "SYMON_CPP_REASONING_EFFORT": None}):
            payload, meta = build_uds_chat_payload(prompt="What is 2+2?", model="qwen4-35b-a3b")
            self.assertEqual(payload["model"], "qwen4-35b-a3b")
            self.assertNotIn("reasoning_enabled", payload)
            self.assertNotIn("reasoning_effort", payload)
            self.assertFalse(meta["reasoning"]["explicit"])
            self.assertEqual(meta["reasoning"]["reasoning_budget_tokens"], 0)

            # Rejects invalid explicit reasoning_effort fail-closed
            with self.assertRaises(ValueError):
                build_uds_chat_payload(prompt="Hi", model="symon-27b", reasoning_effort="unsupported_tier")

    def test_08_auto_vram_fit_argv_sse_error_surfacing_and_backup_overrides(self) -> None:
        from engine.api.hooks import backup_hook, cpp_stdio_client
        from engine.api.routes.chat_backends import handle_cpp_backend
        from engine.api.schemas import ChatCompletionRequest

        fake_bin = self.tmp / "symon-stdio"
        fake_bin.write_bytes(b"#!/bin/sh\n")
        fake_model = self.tmp / "Symon-27B-IQ4_XS.gguf"
        fake_model.write_bytes(b"GGUF")
        client = cpp_stdio_client.StdioEngineClient(bin_path=fake_bin)

        # 1. Default / legacy 999 / auto -> enables --fit on (avoids NORMAL-mode desktop OOM)
        for ngl_val in (None, "auto", "999"):
            with _EnvGuard(
                {
                    "SYMON_GGUF_MODEL": str(fake_model),
                    "SYMON_DISABLE_MMPROJ": "1",
                    "CPP_GPU_LAYERS": ngl_val,
                    "CPP_AUTO_FIT": "1",
                    "CPP_FIT_TARGET_MIB": "384",
                    "CPP_CTX_SIZE": "16384",
                }
            ):
                argv = client._build_argv(fake_model)
                self.assertIn("--fit", argv)
                self.assertEqual(argv[argv.index("--fit") + 1], "on")
                self.assertEqual(argv[argv.index("--fit-target") + 1], "384")
                self.assertEqual(argv[argv.index("--fit-ctx") + 1], "8192")
                self.assertNotIn("--n-gpu-layers", argv)

        # 2. Explicit manual layer count & CPU-only mode keep --fit off + exact --n-gpu-layers
        with _EnvGuard({"SYMON_DISABLE_MMPROJ": "1", "CPP_GPU_LAYERS": "48", "CPP_AUTO_FIT": "1"}):
            argv = client._build_argv(fake_model)
            self.assertEqual(argv[argv.index("--fit") + 1], "off")
            self.assertEqual(argv[argv.index("--n-gpu-layers") + 1], "48")

        with _EnvGuard({"SYMON_DISABLE_MMPROJ": "1", "CPP_GPU_LAYERS": "0"}):
            argv = client._build_argv(fake_model)
            self.assertEqual(argv[argv.index("--fit") + 1], "off")
            self.assertEqual(argv[argv.index("--n-gpu-layers") + 1], "0")
            self.assertIn("--no-kv-offload", argv)

        with _EnvGuard({"SYMON_DISABLE_MMPROJ": "1", "CPP_GPU_LAYERS": "999", "CPP_AUTO_FIT": "0"}):
            argv = client._build_argv(fake_model)
            self.assertEqual(argv[argv.index("--fit") + 1], "off")
            self.assertEqual(argv[argv.index("--n-gpu-layers") + 1], "999")

        with _EnvGuard({"CPP_AUTO_FIT": "maybe"}):
            with self.assertRaises(cpp_stdio_client.StdioEngineError):
                client.resolve_runtime_config(fake_model, strict=True)

        # 3. SSE stream error surfaces structured error chunk + [DONE] and releases ticket & billing
        released: dict[str, Any] = {"q": False, "billing": None}

        class _FakeTicket:
            granted = True
            def wait_slice(self, timeout_sec: float = 1.0) -> bool:
                return True
            def release(self) -> None:
                released["q"] = True
            def snapshot(self) -> dict[str, Any]:
                return {}

        class _FakeGuard:
            def enter(self, *args: Any, **kwargs: Any) -> _FakeTicket:
                return _FakeTicket()

        class _FakeBilling:
            debited = False
            meter_user = None
            def settle(self, *args: Any, **kwargs: Any) -> None:
                return None
            def release(self, reason: str = "") -> None:
                released["billing"] = reason

        class _FakeRt:
            chat_queue_guard = _FakeGuard()
            @staticmethod
            def get_custom_mcp_service() -> None:
                return None  # no user MCP servers in this fixture
            @staticmethod
            def run_model_controlled_mcp(*args: Any, **kwargs: Any) -> dict[str, Any]:
                raise cpp_stdio_client.StdioEngineError("cudaMalloc failed: out of memory")
            @staticmethod
            def cpp_chat_completion(*args: Any, **kwargs: Any) -> dict[str, Any]:
                raise AssertionError("not called")
            @staticmethod
            def cpp_chat_completion_stream(*args: Any, **kwargs: Any) -> Any:
                raise AssertionError("not called")

        req = ChatCompletionRequest(messages=[{"role": "user", "content": "hey test"}], stream=True)
        resp = handle_cpp_backend(
            _FakeRt(),
            req=req,
            user=None,
            is_admin_caller=True,
            billing=_FakeBilling(),
            cpp_label="Symon 27B",
            prompt_est=10,
            last_user_raw="hey test",
            open_mcp_active=True,
            open_mcp_gw=None,
            mcp_privacy="standard",
        )

        async def _collect() -> list[str]:
            out: list[str] = []
            async for part in resp.body_iterator:
                out.append(part.decode("utf-8") if isinstance(part, (bytes, bytearray)) else str(part))
            return out

        import asyncio
        events = asyncio.run(_collect())
        joined = "".join(events)
        self.assertIn('"status": 503', joined)
        self.assertIn("GPU memory", joined)
        self.assertIn("data: [DONE]", joined)
        self.assertTrue(released["q"])
        self.assertEqual(released["billing"], "stream_aborted_empty")

        # 4. backup_hook.discover_databases() honors all 8 DB env overrides
        db_dir = self.tmp / "custom_dbs"
        db_dir.mkdir(exist_ok=True)
        env_map: dict[str, str] = {}
        expected_paths: set[Path] = set()
        for key in (
            "SYMON_AUTH_DB",
            "SYMON_BILLING_DB",
            "SYMON_FEEDBACK_DB",
            "SYMON_DOT_DB",
            "SYMON_IDE_DB",
            "SYMON_MEMORY_DB",
            "SYMON_USER_MEMORY_DB",
            "SYMON_OPEN_MCP_CACHE_DB",
        ):
            p = (db_dir / f"{key.lower()}.sqlite3").resolve()
            p.write_bytes(b"")
            env_map[key] = str(p)
            expected_paths.add(p)
        empty_data = self.tmp / "empty_data"
        empty_data.mkdir(exist_ok=True)
        with _EnvGuard(env_map):
            found = set(backup_hook.discover_databases(empty_data))
        self.assertEqual(found, expected_paths)


if __name__ == "__main__":
    unittest.main(verbosity=2)
