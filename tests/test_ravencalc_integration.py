#!/usr/bin/env python3
"""Comprehensive integration tests for RavenCalc as SymonChat's first native app.

Covers:
  1. Mathematical accuracy across calculus, algebra, exact evaluation, and safe SVG plotting.
  2. Auth (401), billing reservation/debit (1 tok / 402), admin chat switch (503), and wide-int/AST guards.
  3. Reusable First-Party Registry + Symon 27B automatic tool selection & SSE `app_cards` streaming.
  4. Real headless Chromium Desktop (1280x860) and Mobile (390x844) tests:
     - + menu -> RavenCalc manual insertion inside chat
     - Inline interactive KaTeX equation, step derivation toggle, interactive SVG graph & zoom/probe
     - Canonical standalone /calculate/ route (+ 301 from /ravencalc/) + Ask Symon context handoff + auth gating
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "engine" / "api"
for p in (str(REPO_ROOT),):
    if p not in sys.path:
        sys.path.insert(0, p)


class RavenCalcEngineAndOrchestrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp_path = Path(self._tmp.name)

        env_keys = (
            "SYMON_AUTOLOAD",
            "CUDA_VISIBLE_DEVICES",
            "SYMON_AUTH_DB_PATH",
            "SYMON_BILLING_DB_PATH",
            "SYMON_REQUIRE_AUTH",
            "SYMON_CHAT_DEFAULT_BACKEND",
            "SYMON_CPP_CHAT_API",
        )
        old_env = {k: os.environ.get(k) for k in env_keys}
        self.addCleanup(
            lambda: [
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                for k, v in old_env.items()
            ]
        )

        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        os.environ["SYMON_AUTH_DB_PATH"] = str(tmp_path / "auth.sqlite3")
        os.environ["SYMON_BILLING_DB_PATH"] = str(tmp_path / "billing.sqlite3")
        os.environ["SYMON_REQUIRE_AUTH"] = "1"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        os.environ["SYMON_CPP_CHAT_API"] = "chat"

        import engine.api.hooks.auth_hook as auth_hook
        import engine.api.hooks.billing_hook as billing_hook
        import engine.api.hooks.open_mcp_gateway as omg
        from engine.api import app as api_app

        self.auth_hook = auth_hook.AuthAccessHook(tmp_path / "auth.sqlite3")
        self.billing_hook = billing_hook.BillingLedgerHook(tmp_path / "billing.sqlite3")
        self.gw = omg.OpenMcpGateway(cache_db_path=tmp_path / "mcp_cache.sqlite3")

        orig_auth = api_app.auth_hook
        orig_billing = api_app.billing_hook
        orig_gw = omg._DEFAULT_GATEWAY
        orig_backend = api_app.CHAT_DEFAULT_BACKEND

        api_app.auth_hook = self.auth_hook
        api_app.billing_hook = self.billing_hook
        omg._DEFAULT_GATEWAY = self.gw
        api_app.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore() -> None:
            api_app.auth_hook = orig_auth
            api_app.billing_hook = orig_billing
            omg._DEFAULT_GATEWAY = orig_gw
            api_app.CHAT_DEFAULT_BACKEND = orig_backend

        self.addCleanup(_restore)
        self.api_app = api_app

    def test_01_mathematical_accuracy_factor_expand_evaluate_and_plot(self) -> None:
        from engine.app.ravencalc import RavenCalcError, run_plot, run_request

        fac = run_request({"operation": "factor", "expression": "x**4 - 16"})
        self.assertTrue(fac["ok"])
        self.assertTrue(fac["check"]["passed"])
        self.assertEqual(fac["result"]["text"], "(x - 2)*(x + 2)*(x**2 + 4)")

        exp_res = run_request({"operation": "expand", "expression": "(x + 3)**2"})
        self.assertEqual(exp_res["result"]["text"], "x**2 + 6*x + 9")
        self.assertTrue(exp_res["check"]["passed"])

        ev = run_request({"operation": "evaluate", "expression": "sqrt(x**2)", "variable": "x", "at": {"x": "-3"}})
        self.assertEqual(ev["result"]["text"], "3")

        plot_ok = run_plot({"expression": "x**2 - 4", "variable": "x", "x_min": -5, "x_max": 5, "include_derivative": True})
        self.assertEqual(plot_ok["schema"], "ravencalc/plot/v1")
        self.assertEqual(len(plot_ok["series"]), 2)
        self.assertEqual(plot_ok["series"][0]["expression"], "x**2 - 4")
        self.assertEqual(plot_ok["series"][1]["expression"], "2*x")
        self.assertEqual(plot_ok["series"][0]["y_intercept"], -4.0)
        zeros = plot_ok["series"][0]["approx_zeros"]
        self.assertTrue(any(abs(z + 2.0) < 0.01 for z in zeros), f"missing root near -2 in {zeros}")
        self.assertTrue(any(abs(z - 2.0) < 0.01 for z in zeros), f"missing root near 2 in {zeros}")

        # Asymptote pole splitting for 1/x must stay bounded and insert gap breaks
        plot_pole = run_plot({"expression": "1/x", "x_min": -4, "x_max": 4, "samples": 80})
        pts = plot_pole["series"][0]["points"]
        self.assertIn(None, pts)

        with self.assertRaises(RavenCalcError):
            run_plot({"expression": "__import__('os').system('id')", "x_min": -1, "x_max": 1})

    def test_02_ravencalc_http_auth_billing_and_switch_controls(self) -> None:
        client = TestClient(self.api_app.app)

        # Unauthenticated calls fail closed (401) under SYMON_REQUIRE_AUTH=1
        r_unauth = client.post("/api/ravencalc/compute", json={"operation": "simplify", "expression": "x + x"})
        self.assertEqual(r_unauth.status_code, 401)
        r_plot_unauth = client.post("/api/ravencalc/plot", json={"expression": "sin(x)"})
        self.assertEqual(r_plot_unauth.status_code, 401)

        # Funded customer: 20 tokens -> computes simplify (without steps rejection!), debits 1 token
        cust = self.auth_hook.create_user("calc-cust@example.test", role="customer", password="StrongCalc!123")
        tok = self.auth_hook.create_customer_api_token(cust["id"], "calc-key")["token"]
        hdrs = {"Authorization": f"Bearer {tok}"}

        # 0 balance initially -> 402
        r_402 = client.post("/api/ravencalc/compute", json={"operation": "simplify", "expression": "x + x"}, headers=hdrs)
        self.assertEqual(r_402.status_code, 402)

        self.billing_hook.credit_tokens(user_id=cust["id"], email=cust["email"], tokens=5, kind="admin_grant", note="calc-seed")

        # Invalid expression returns 400 and releases reservation (zero lost tokens)
        r_bad = client.post(
            "/api/ravencalc/compute",
            json={"operation": "simplify", "expression": "x**", "idempotency_key": "rc-err-release-1"},
            headers=hdrs,
        )
        self.assertEqual(r_bad.status_code, 400)
        self.assertEqual(self.billing_hook.get_balance(cust["id"], cust["email"]), 5)
        with self.billing_hook._connect() as conn:
            rel_row = conn.execute(
                "SELECT status, reserved_tokens, actual_tokens FROM token_reservations WHERE idempotency_key = ?",
                ("rc:rc-err-release-1",),
            ).fetchone()
        self.assertIsNotNone(rel_row)
        self.assertEqual(rel_row["status"], "released")
        self.assertEqual(rel_row["reserved_tokens"], 1)
        self.assertEqual(rel_row["actual_tokens"], 0)

        # Valid simplify settles hold (debits 1 token); duplicate idempotency_key -> 409 with zero extra debit
        r_ok = client.post(
            "/api/ravencalc/compute",
            json={"operation": "simplify", "expression": "x + x", "idempotency_key": "rc-idem-1"},
            headers=hdrs,
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        body = r_ok.json()
        self.assertEqual(body["result"]["text"], "2*x")
        self.assertEqual(body["usage"]["billed_tokens"], 1)
        self.assertEqual(body["usage"]["remaining_tokens"], 4)
        with self.billing_hook._connect() as conn:
            set_row = conn.execute(
                "SELECT status, reserved_tokens, actual_tokens FROM token_reservations WHERE idempotency_key = ?",
                ("rc:rc-idem-1",),
            ).fetchone()
        self.assertIsNotNone(set_row)
        self.assertEqual(set_row["status"], "settled")
        self.assertEqual(set_row["reserved_tokens"], 1)
        self.assertEqual(set_row["actual_tokens"], 1)

        r_dup = client.post(
            "/api/ravencalc/compute",
            json={"operation": "simplify", "expression": "x + x", "idempotency_key": "rc-idem-1"},
            headers=hdrs,
        )
        self.assertEqual(r_dup.status_code, 409, r_dup.text)
        self.assertEqual(self.billing_hook.get_balance(cust["id"], cust["email"]), 4)

        # Valid evaluate using `at` & plot both debit 1 each -> 2 left
        r_eval = client.post(
            "/api/ravencalc/compute",
            json={"operation": "evaluate", "expression": "x**2 + 1", "at": {"x": "4"}},
            headers=hdrs,
        )
        self.assertEqual(r_eval.status_code, 200, r_eval.text)
        self.assertEqual(r_eval.json()["result"]["text"], "17")
        self.assertEqual(r_eval.json()["usage"]["remaining_tokens"], 3)

        r_plot = client.post(
            "/api/ravencalc/plot",
            json={"expression": "sin(x)", "x_min": -3.14, "x_max": 3.14, "include_derivative": True},
            headers=hdrs,
        )
        self.assertEqual(r_plot.status_code, 200, r_plot.text)
        self.assertEqual(len(r_plot.json()["series"]), 2)
        self.assertEqual(r_plot.json()["usage"]["remaining_tokens"], 2)

        # Admin chat switch OFF blocks customer direct API too (503) without debiting
        from engine.api.hooks.auth_hook import SETTING_CUSTOMER_CHAT_ENABLED

        self.auth_hook.set_setting(SETTING_CUSTOMER_CHAT_ENABLED, "0", actor_user_id=None, actor_email="test-admin")
        try:
            r_503 = client.post("/api/ravencalc/compute", json={"operation": "factor", "expression": "x**2 - 1"}, headers=hdrs)
            self.assertEqual(r_503.status_code, 503)
            self.assertEqual(self.billing_hook.get_balance(cust["id"], cust["email"]), 2)
        finally:
            self.auth_hook.set_setting(SETTING_CUSTOMER_CHAT_ENABLED, "1", actor_user_id=None, actor_email="test-admin")

        # 90 req/min rate limit -> 429 with zero debit
        import time as _time
        import engine.api.dependencies as api_deps
        rl_key = f"u:{cust['id']}"
        now_m = _time.monotonic()
        with api_deps._RAVEN_RL_LOCK:
            orig_hits = list(api_deps._RAVEN_RATE_HITS.get(rl_key, []))
            api_deps._RAVEN_RATE_HITS[rl_key].clear()
            api_deps._RAVEN_RATE_HITS[rl_key].extend([now_m] * 90)
        try:
            r_429 = client.post("/api/ravencalc/compute", json={"operation": "simplify", "expression": "x + 1"}, headers=hdrs)
            self.assertEqual(r_429.status_code, 429)
            self.assertEqual(self.billing_hook.get_balance(cust["id"], cust["email"]), 2)
        finally:
            with api_deps._RAVEN_RL_LOCK:
                api_deps._RAVEN_RATE_HITS[rl_key].clear()
                api_deps._RAVEN_RATE_HITS[rl_key].extend(orig_hits)

    def test_02b_ravencalc_and_calculate_redirects_exact_location_encoded_repeated_params(self) -> None:
        """Canonical /calculate/ with 301 aliases /calculate, /ravencalc, /ravencalc/ preserving encoded & repeated query params."""
        import portal.flask_app as pf

        fc = pf.app.test_client()
        qs = "expr=x%2B1&tag=a&tag=b&note=hello%20world"
        for src in ("/calculate", "/ravencalc", "/ravencalc/"):
            r_bare = fc.get(src, follow_redirects=False)
            self.assertEqual(r_bare.status_code, 301, f"{src} should 301")
            self.assertEqual(r_bare.headers.get("Location"), "/calculate/")

            r_qs = fc.get(f"{src}?{qs}", follow_redirects=False)
            self.assertEqual(r_qs.status_code, 301, f"{src}?{qs} should 301")
            self.assertEqual(r_qs.headers.get("Location"), f"/calculate/?{qs}")

        # Canonical /calculate/ serves directly with 200 (zero redirect loop) when dist is present
        if (pf.WEB_DIST_DIR / "index.html").is_file():
            r_final = fc.get(f"/calculate/?{qs}", follow_redirects=False)
            self.assertEqual(r_final.status_code, 200)
            self.assertIn(b'id="root"', r_final.data)

    def test_03_first_party_selection_orchestration_and_streaming_app_cards(self) -> None:
        """Verifies first-party tool routing and MOCKED chat SSE `app_cards` plumbing (explicitly NOT real LLM generation)."""
        from engine.app.first_party_registry import select_first_party_tools
        from engine.api.hooks.open_mcp_orchestrator import run_model_controlled_mcp

        # Zero bloat on casual chat; triggers accurately on math/calculus/graphing
        self.assertEqual(select_first_party_tools("Good morning!"), [])
        self.assertEqual(select_first_party_tools("Create a green SVG crest"), [])
        calc_cands = select_first_party_tools("Differentiate x^3 * sin(x) and graph it", privacy_mode="zero_egress")
        self.assertEqual({t["tool_name"] for t in calc_cands}, {"ravencalc_compute", "ravencalc_plot"})
        self.assertEqual(select_first_party_tools("Differentiate x^3", privacy_mode="offline"), [])

        # End-to-end streaming `/v1/chat/completions` invokes both RavenCalc compute & plot
        cust = self.auth_hook.create_user("stream-math@example.test", role="customer", password="MathPass!123")
        tok = self.auth_hook.create_customer_api_token(cust["id"], "stream-key")["token"]
        self.billing_hook.credit_tokens(user_id=cust["id"], email=cust["email"], tokens=600, kind="admin_grant", note="math-test")
        client = TestClient(self.api_app.app)

        phase_calls: list[dict] = []

        def fake_phase1(payload: dict):
            phase_calls.append(payload)
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                '<tool_call>{"name":"symon_app_ravencalc::ravencalc_compute","arguments":{"operation":"differentiate","expression":"x**3 * sin(x)","variable":"x","steps":true}}</tool_call>\n'
                                '<tool_call>{"name":"symon_app_ravencalc::ravencalc_plot","arguments":{"expression":"x**3 * sin(x)","x_min":-6,"x_max":6,"include_derivative":true}}</tool_call>'
                            ),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 80, "completion_tokens": 45, "total_tokens": 125},
            }

        def fake_stream(payload: dict):
            last_user = payload["messages"][-1]["content"]
            assert '<first_party_app_evidence app="ravencalc"' in last_user
            assert "x**3*cos(x) + 3*x**2*sin(x)" in last_user
            yield f"data: {json.dumps({'choices': [{'index': 0, 'delta': {'content': 'By the product rule, the derivative is $x^3\\\\cos(x) + 3x^2\\\\sin(x)$.'}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 150, 'completion_tokens': 22, 'total_tokens': 172}})}\n\n"
            yield "data: [DONE]\n\n"

        with (
            patch.object(self.api_app, "_enforce_model_activation", return_value=None),
            patch.object(self.api_app, "cpp_chat_completion", side_effect=fake_phase1),
            patch.object(self.api_app, "cpp_chat_completion_stream", side_effect=fake_stream),
        ):
            r = client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "messages": [{"role": "user", "content": "Differentiate x^3*sin(x) and plot its derivative"}],
                    "stream": True,
                },
            )
            self.assertEqual(r.status_code, 200, r.text)
            chunks = []
            for ln in r.text.splitlines():
                if ln.startswith("data: ") and not ln.endswith("[DONE]"):
                    chunks.append(json.loads(ln[6:]))

            app_card_chunks = [c for c in chunks if c.get("app_cards")]
            self.assertTrue(app_card_chunks, f"Expected app_cards chunk, got: {chunks}")
            cards = app_card_chunks[0]["app_cards"]
            self.assertEqual(len(cards), 2)
            self.assertEqual(cards[0]["kind"], "compute")
            self.assertEqual(cards[0]["standalone_href"], "/calculate/")
            self.assertEqual(cards[0]["result"]["text"], "x**3*cos(x) + 3*x**2*sin(x)")
            self.assertEqual(cards[1]["kind"], "plot")
            self.assertEqual(cards[1]["standalone_href"], "/calculate/")
            self.assertEqual(len(cards[1]["plot"]["series"]), 2)
            rec_chunks = [c for c in chunks if c.get("tool_executions")]
            self.assertEqual(rec_chunks[0]["tool_executions"][0]["connector_id"], "symon_app_ravencalc")
            self.assertEqual(rec_chunks[0]["tool_executions"][0]["network_egress"], "none")
            text_out = "".join((c.get("choices") or [{}])[0].get("delta", {}).get("content", "") for c in chunks)
            self.assertIn("product rule", text_out)

    def test_03b_requested_vs_inferred_across_privacy_modes(self) -> None:
        """Requested vs inferred, not on vs off (Garrett, 2026-12-15).

        - Inferred math ("What is 12*(3+4)?") never runs RavenCalc on its own. In standard mode it carries an
          offer the user can confirm; under "offline" there is no tool pass and no offer at all.
        - A request for the calculator is honoured in every mode, "offline" included, with nothing but
          first-party tools in play there.
        Every case goes through the real streaming /v1/chat/completions route. The dummy model's
        tool-selection pass always asks for ravencalc_compute, so a leak shows up as a card or execution.
        """
        from engine.app.first_party_registry import ravencalc_intent, ravencalc_offer, select_first_party_tools
        from engine.api.hooks.open_mcp_orchestrator import run_model_controlled_mcp

        inferred = "What is 12*(3+4)?"
        requested = "Open the calculator and work out 12*(3+4)"
        self.assertEqual(ravencalc_intent(inferred), "inferred")
        self.assertEqual(ravencalc_intent(requested), "requested")
        for mode in ("standard", "offline"):
            self.assertEqual(select_first_party_tools(inferred, privacy_mode=mode), [], mode)
            self.assertEqual({t["tool_name"] for t in select_first_party_tools(requested, privacy_mode=mode)},
                             {"ravencalc_compute", "ravencalc_plot"}, mode)
        self.assertEqual(select_first_party_tools(inferred, privacy_mode="offline", force_check=True), [])
        self.assertEqual(ravencalc_offer(inferred)["request"], {"operation": "simplify", "expression": "12*(3+4)"})
        self.assertIsNone(ravencalc_offer(inferred, privacy_mode="offline"))
        self.assertIsNone(ravencalc_offer(requested))
        for chatter in ("explain graph databases", "I rated it 5/10", "Good morning!"):
            self.assertIsNone(ravencalc_offer(chatter), chatter)

        phase1_calls: list[dict] = []

        def phase1_asks_for_ravencalc(payload: dict):
            phase1_calls.append(payload)
            return {
                "choices": [{"message": {"role": "assistant", "content": (
                    '<tool_call>{"name":"symon_app_ravencalc::ravencalc_compute",'
                    '"arguments":{"operation":"simplify","expression":"12*(3+4)"}}</tool_call>'
                )}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            }

        res = run_model_controlled_mcp(
            {"messages": [{"role": "user", "content": inferred}]},
            llm_complete_fn=phase1_asks_for_ravencalc, gateway=self.gw, force_check=True, privacy_mode="offline",
        )
        self.assertFalse(res.get("tool_executions"), res)
        self.assertFalse(res.get("app_cards"), res)
        self.assertFalse(res.get("app_offers"), res)

        cust = self.auth_hook.create_user("offline-math@example.test", role="customer", password="MathPass!123")
        tok = self.auth_hook.create_customer_api_token(cust["id"], "offline-key")["token"]
        self.billing_hook.credit_tokens(user_id=cust["id"], email=cust["email"], tokens=2000, kind="admin_grant", note="privacy-test")
        client = TestClient(self.api_app.app)
        evidence_seen: list[bool] = []

        def stream(payload: dict):
            evidence_seen.append("first_party_app_evidence" in payload["messages"][-1]["content"])
            yield f"data: {json.dumps({'choices': [{'index': 0, 'delta': {'content': '12*(3+4) = 84.'}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 12, 'completion_tokens': 6, 'total_tokens': 18}})}\n\n"
            yield "data: [DONE]\n\n"

        def turn(text: str, mode: str) -> dict:
            phase1_calls.clear()
            evidence_seen.clear()
            with (
                patch.object(self.api_app, "_enforce_model_activation", return_value=None),
                patch.object(self.api_app, "cpp_chat_completion", side_effect=phase1_asks_for_ravencalc),
                patch.object(self.api_app, "cpp_chat_completion_stream", side_effect=stream),
            ):
                r = client.post(
                    "/v1/chat/completions",
                    headers={"Authorization": f"Bearer {tok}"},
                    json={"messages": [{"role": "user", "content": text}], "stream": True,
                          "use_open_mcp": True, "mcp_privacy_mode": mode},
                )
            self.assertEqual(r.status_code, 200, r.text)
            chunks = [json.loads(ln[6:]) for ln in r.text.splitlines() if ln.startswith("data: ") and not ln.endswith("[DONE]")]
            pick = lambda key: [x for c in chunks for x in (c.get(key) or [])]
            text_out = "".join((c.get("choices") or [{}])[0].get("delta", {}).get("content", "") for c in chunks)
            candidates = [n for c in chunks for n in ((c.get("mcp_status") or {}).get("candidates") or [])]
            return {"cards": pick("app_cards"), "offers": pick("app_offers"), "runs": pick("tool_executions"),
                    "phase1": len(phase1_calls), "evidence": any(evidence_seen), "text": text_out, "candidates": candidates}

        # Inferred + offline: no tool pass, no card, no offer.
        t = turn(inferred, "offline")
        self.assertEqual((t["phase1"], t["cards"], t["runs"], t["offers"], t["evidence"]), (0, [], [], [], False), t)
        self.assertIn("84", t["text"])

        # Inferred + standard: RavenCalc does not run; the Workbench is offered for the user to confirm.
        t = turn(inferred, "standard")
        self.assertEqual(t["cards"], [], t)
        self.assertFalse([r for r in t["runs"] if r.get("connector_id") == "symon_app_ravencalc"], t)
        self.assertEqual([o["request"]["expression"] for o in t["offers"]], ["12*(3+4)"], t)
        self.assertFalse(t["evidence"], t)

        # Requested + offline: honoured, with only first-party tools in play and no offer.
        t = turn(requested, "offline")
        self.assertEqual([c["result"]["text"] for c in t["cards"]], ["84"], t)
        self.assertEqual({r["network_egress"] for r in t["runs"]}, {"none"}, t)
        self.assertTrue(t["candidates"] and all(n.startswith("symon_app_ravencalc::") for n in t["candidates"]), t)
        self.assertEqual(t["offers"], [], t)
        self.assertTrue(t["evidence"], t)

        # Requested + standard: same calculator.
        t = turn(requested, "standard")
        self.assertEqual([c["result"]["text"] for c in t["cards"]], ["84"], t)
        self.assertEqual(t["offers"], [], t)

    def test_04_cpp_hook_stdio_completions_and_native_shape_fallback(self) -> None:
        from engine.api.hooks import cpp_hook

        seen_ops: list[str] = []

        class FakeStdio:
            def __init__(self, *, native: bool) -> None:
                self.native = native

            def request_json(self, op: str, body: dict, timeout: float = 180.0):
                seen_ops.append(op)
                if self.native:
                    return 200, {
                        "content": ' <tool_call>{"name":"symon_app_ravencalc::ravencalc_compute","arguments":{"operation":"solve","expression":"x**2 - 1"}}</tool_call>',
                        "stop": True,
                        "stop_type": "eos",
                        "timings": {"prompt_n": 42, "predicted_n": 19},
                    }
                return 200, {
                    "choices": [{"text": "The roots are -1 and 1.", "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 6, "total_tokens": 16},
                }

            def stream_sse(self, op: str, body: dict, timeout: float = 180.0):
                seen_ops.append(f"stream:{op}")
                yield b'data: {"content":"Result","stop":false}\n\n'
                yield b'data: {"content":" = 2","stop":false}\n\n'
                yield b'data: {"content":"","stop":true,"stop_type":"eos","timings":{"prompt_n":5,"predicted_n":3}}\n\n'

        with (
            patch.object(cpp_hook, "_use_stdio_inference", return_value=True),
            patch.object(cpp_hook, "get_stdio_engine", return_value=FakeStdio(native=True)),
        ):
            res_native = cpp_hook.cpp_chat_completion({"messages": [{"role": "user", "content": "solve x^2 - 1"}]})
            self.assertEqual(seen_ops[-1], "completions")
            self.assertIn("symon_app_ravencalc::ravencalc_compute", res_native["choices"][0]["message"]["content"])
            self.assertEqual(res_native["usage"], {"prompt_tokens": 42, "completion_tokens": 19, "total_tokens": 61})

            chunks = list(cpp_hook.cpp_chat_completion_stream({"messages": [{"role": "user", "content": "hi"}]}))
            self.assertEqual(seen_ops[-1], "stream:completions")
            joined = "".join(
                json.loads(ln.decode("utf-8")[6:])["choices"][0]["delta"].get("content", "")
                for ln in chunks
                if ln.startswith(b"data: {")
            )
            self.assertEqual(joined, "Result = 2")
            meta_events = [
                json.loads(ln.decode("utf-8")[6:])
                for ln in chunks
                if ln.startswith(b"data: {")
            ]
            self.assertTrue(any(ev.get("usage", {}).get("total_tokens") == 8 for ev in meta_events))

        with (
            patch.object(cpp_hook, "_use_stdio_inference", return_value=True),
            patch.object(cpp_hook, "get_stdio_engine", return_value=FakeStdio(native=False)),
        ):
            res_oai = cpp_hook.cpp_chat_completion({"messages": [{"role": "user", "content": "solve x^2 - 1"}]})
            self.assertEqual(res_oai["choices"][0]["message"]["content"], "The roots are -1 and 1.")
            self.assertEqual(res_oai["usage"]["total_tokens"], 16)

    def test_05_canonical_calculate_route_and_legacy_redirects(self) -> None:
        from portal import flask_app as pf

        fc = pf.app.test_client()
        r_bare = fc.get("/calculate", follow_redirects=False)
        self.assertEqual(r_bare.status_code, 301)
        self.assertEqual(r_bare.headers.get("Location"), "/calculate/")

        for legacy in ("/ravencalc", "/ravencalc/"):
            r_old = fc.get(legacy, follow_redirects=False)
            self.assertEqual(r_old.status_code, 301)
            self.assertEqual(r_old.headers.get("Location"), "/calculate/")

        r_old_qs = fc.get("/ravencalc/?expr=sin(x)", follow_redirects=False)
        self.assertEqual(r_old_qs.status_code, 301)
        self.assertEqual(r_old_qs.headers.get("Location"), "/calculate/?expr=sin(x)")

        if (pf.WEB_DIST_DIR / "index.html").is_file():
            r_calc = fc.get("/calculate/", follow_redirects=False)
            self.assertEqual(r_calc.status_code, 200)


class RavenCalcBrowserUxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_graphite_browser_checks import GraphiteBrowserChecks as _GBC

        cls._harness_cls = _GBC
        _GBC.setUpClass()
        cls.base = _GBC()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._harness_cls.tearDownClass()

    def test_workbench_offer_waits_for_consent_cancel_keeps_chat_and_tools_stay_reachable(self) -> None:
        """Garrett's three Workbench fixes, on a seeded chat whose last answer carries a pending offer.

        1. Nothing switches before consent: header, cards and conversation are unchanged while it is pending.
        2. Declining (the "Not now" button, or typing "cancel") leaves the normal chat: no card, same title.
        3. Confirming opens the Workbench in the same chat, and the + menu and sidebar Tools still open.
        """
        email = "qa-wallet@example.test"
        conv = {
            "id": "c_offer_audit", "title": "Arithmetic",
            "messages": [
                {"role": "user", "content": "What is 12*(3+4)?"},
                {"role": "assistant", "content": "12*(3+4) = 84.", "meta": "", "streaming": False,
                 "appOffer": {"app_id": "ravencalc", "kind": "offer", "intent": "inferred", "title": "RavenCalc Workbench",
                              "request": {"operation": "simplify", "expression": "12*(3+4)"}, "state": "pending"}},
            ],
        }
        seed_js = (
            f"localStorage.setItem('symonchat_convs_v2_{email}', {json.dumps(json.dumps([conv]))}); location.reload();"
        )
        state_js = """(() => ({
          title: document.getElementById('active-conv-title')?.textContent,
          offers: document.querySelectorAll('[data-app-offer]').length,
          cards: document.querySelectorAll('.rc-card').length,
          convs: JSON.parse(localStorage.getItem('symonchat_convs_v2_EMAIL') || '[]').length,
          last: [...document.querySelectorAll('.turn')].pop()?.textContent || '',
        }))()""".replace("EMAIL", email)

        async def run() -> None:
            ws, cdp, tid = await self.base._open_page(f"{self.base.portal_base}/symonchat/", 1280, 860, False)
            try:
                await cdp.wait_for("!!document.getElementById('sc-in-email') || !!document.getElementById('sc-chat-view')")
                if not await cdp.eval("!!document.getElementById('sc-chat-view')"):
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'qa-wallet@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'QaWalletPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("!!document.getElementById('sc-chat-view')")

                async def seed() -> dict:
                    await cdp.eval(seed_js)
                    await cdp.wait_for("!!document.querySelector('[data-app-offer=\"ravencalc\"]')", timeout=12.0)
                    return await cdp.eval(state_js)

                # 1. Pending: nothing has switched.
                st = await seed()
                self.assertEqual((st["title"], st["offers"], st["cards"], st["convs"]), ("Arithmetic", 1, 0, 1), st)
                shots_env = os.environ.get("SYMON_TEST_SHOTS_DIR", "").strip()
                if shots_env:
                    for name, width, height, mobile in (("desktop", 1280, 860, False), ("phone", 390, 844, True)):
                        await cdp.call("Emulation.setDeviceMetricsOverride",
                                       {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": mobile})
                        await asyncio.sleep(0.4)
                        self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
                        Path(shots_env, f"workbench_offer_{name}.png").write_bytes(
                            base64.b64decode((await cdp.call("Page.captureScreenshot", {"format": "png"}))["data"]))
                    await cdp.call("Emulation.setDeviceMetricsOverride",
                                   {"width": 1280, "height": 860, "deviceScaleFactor": 1, "mobile": False})

                # 2a. "Not now": offer gone, still the normal chat.
                await cdp.eval("document.querySelector('[data-offer-dismiss]').click()")
                await cdp.wait_for("!document.querySelector('[data-app-offer]')")
                st = await cdp.eval(state_js)
                self.assertEqual((st["title"], st["cards"], st["convs"]), ("Arithmetic", 0, 1), st)

                # 2b. Typing "cancel": answered locally, still the normal chat.
                await seed()
                await cdp.eval("""(() => {
                  const ta = document.getElementById('sc-input');
                  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(ta, 'cancel');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                  document.getElementById('btn-sc-send').click();
                })()""")
                await cdp.wait_for("!document.querySelector('[data-app-offer]') && document.body.textContent.includes('staying in chat')")
                st = await cdp.eval(state_js)
                self.assertEqual((st["title"], st["cards"], st["convs"]), ("Arithmetic", 0, 1), st)

                # 3. Confirm: the Workbench opens in this chat with the offered expression; the title stays.
                await seed()
                await cdp.eval("document.querySelector('[data-offer-accept]').click()")
                await cdp.wait_for("!!document.querySelector('.rc-card .rc-expr-input')")
                st = await cdp.eval(state_js)
                self.assertEqual((st["title"], st["offers"], st["convs"]), ("Arithmetic", 0, 1), st)
                self.assertEqual(await cdp.eval("document.querySelector('.rc-card .rc-expr-input').value"), "12*(3+4)")

                # ...and the way out stays reachable: the + menu and the sidebar Tools page both open.
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.wait_for("!!document.getElementById('plus-open-connectors')")
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.eval("document.getElementById('btn-toggle-dot').click()")
                await cdp.wait_for("!!document.getElementById('sc-tools')")
                await cdp.eval("document.getElementById('sc-tools-close').click()")
            finally:
                await self.base._close_page(ws, cdp, tid)

        asyncio.run(run())

    def test_ravencalc_plus_menu_inline_interactive_plot_standalone_and_mobile(self) -> None:
        shots_env = os.environ.get("SYMON_TEST_SHOTS_DIR", "").strip()
        shots_dir = Path(shots_env) if shots_env else Path(self.base.tmp_dir) / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        self.base.billing.credit_tokens(
            user_id=self.base.wallet_user["id"],
            email=self.base.wallet_user["email"],
            tokens=100,
            kind="admin_grant",
            note="ravencalc-browser-test",
        )

        async def run() -> None:
            ws, cdp, tid = await self.base._open_page(f"{self.base.portal_base}/symonchat/", 1280, 860, False)
            try:
                await cdp.wait_for("!!document.getElementById('sc-in-email') || !!document.getElementById('sc-chat-view')")
                if not await cdp.eval("!!document.getElementById('sc-chat-view')"):
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'qa-wallet@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'QaWalletPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("!!document.getElementById('sc-chat-view')")

                # 1. Open + menu -> verify RavenCalc item and launch inline widget (0 chat mode bloat)
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.wait_for("!!document.getElementById('plus-open-ravencalc')")
                self.assertEqual(await cdp.eval("document.querySelectorAll('.composer-mode-bar, [data-studio-mode]').length"), 0)
                await cdp.eval("document.getElementById('plus-open-ravencalc').click()")
                await cdp.wait_for("!!document.querySelector('.rc-card[data-app-id=\"ravencalc\"] .rc-expr-input')")

                # 2. Enter differentiate expression and compute -> renders KaTeX exact solution via real /api/ravencalc/compute
                await cdp.eval("""(() => {
                  const sel = document.querySelector('.rc-card select[aria-label="RavenCalc Operation"]');
                  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(sel, 'differentiate');
                  sel.dispatchEvent(new Event('change', { bubbles: true }));
                  const inp = document.querySelector('.rc-card .rc-expr-input');
                  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(inp, 'x**3 * sin(x)');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                  document.querySelector('.rc-card .rc-run-btn').click();
                })()""")
                await cdp.wait_for("!!document.querySelector('.rc-card .rc-plain-code')?.textContent?.includes('cos(x)')")
                inline_metrics = await cdp.eval("""(() => ({
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                  katexCount: document.querySelectorAll('.rc-card .katex').length,
                  plain: document.querySelector('.rc-card .rc-plain-code')?.textContent?.trim(),
                  stepsCount: document.querySelectorAll('.rc-card .rc-step-row').length,
                }))()""")
                self.assertLessEqual(inline_metrics["overflow"], 0)
                self.assertGreaterEqual(inline_metrics["katexCount"], 1)
                self.assertIn("x**3*cos(x) + 3*x**2*sin(x)", inline_metrics["plain"])
                self.assertGreaterEqual(inline_metrics["stepsCount"], 2)

                # 2b. No "app mode": inside the RavenCalc conversation the composer, its + menu and the
                # sidebar Tools page all stay reachable, so the user can change tools without a new chat.
                self.assertTrue(await cdp.eval("!!document.querySelector('#sc-chat-view textarea')"))
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.wait_for("!!document.getElementById('plus-open-connectors')")
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.wait_for("!document.getElementById('plus-open-connectors')")
                await cdp.eval("document.getElementById('btn-toggle-dot').click()")
                await cdp.wait_for("!!document.getElementById('sc-tools')")
                await cdp.eval("document.getElementById('sc-tools-close').click()")
                await cdp.wait_for("!document.getElementById('sc-tools')")

                # 3. Click Plot icon inside inline RavenCalc -> renders interactive SVG curve & f'(x) toggle + pointer probe
                await cdp.eval("document.querySelector('.rc-card [aria-label=\"Plot graph\"]').click()")
                await cdp.wait_for("document.querySelectorAll('.rc-graph-svg polyline').length >= 1")
                await cdp.eval("document.querySelector('.rc-graph-tools button[title*=\"derivative\"]')?.click()")
                await cdp.wait_for("document.querySelectorAll('.rc-graph-svg polyline').length >= 2")
                await cdp.eval("document.querySelector('.rc-graph-tools [aria-label=\"Zoom in domain\"]')?.click()")
                await cdp.wait_for("document.querySelector('.rc-plot-stats')?.textContent?.includes('-6.25')")
                await cdp.eval("""(() => {
                  const svg = document.querySelector('.rc-graph-svg');
                  const r = svg.getBoundingClientRect();
                  svg.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, clientX: r.left + r.width * 0.6, clientY: r.top + r.height * 0.5 }));
                  svg.scrollIntoView({ block: 'center' });
                })()""")
                await cdp.wait_for("!!document.querySelector('.rc-probe-readout')")

                import base64
                (shots_dir / "ravencalc_desktop_inline.png").write_bytes(
                    base64.b64decode((await cdp.call("Page.captureScreenshot", {"format": "png"}))["data"])
                )

                # 4. Verify iPhone 390x844 mobile viewport fit & 0 horizontal overflow
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                await asyncio.sleep(0.25)
                await cdp.eval("document.querySelector('.rc-graph-svg')?.scrollIntoView({ block: 'center' })")
                mob_ov = await cdp.eval("document.documentElement.scrollWidth - window.innerWidth")
                self.assertLessEqual(mob_ov, 0)
                self.assertEqual(
                    await cdp.eval("document.querySelector('.rc-card a[aria-label=\"Open standalone RavenCalc\"]')?.getAttribute('href')"),
                    "/calculate/",
                )
                (shots_dir / "ravencalc_mobile_inline.png").write_bytes(
                    base64.b64decode((await cdp.call("Page.captureScreenshot", {"format": "png"}))["data"])
                )

                # 5. Verify exact HTTP 301 Location with encoded & repeated params, then navigate /ravencalc -> /calculate/, direct refresh on mobile & desktop
                import urllib.error
                import urllib.request
                from tests._browser_harness import NoRedirectHandler

                no_redir = urllib.request.build_opener(NoRedirectHandler())
                enc_qs = "expr=x%2B1&tag=a&tag=b&note=hello%20world"
                for src_path, exp_loc in (
                    ("/calculate", "/calculate/"),
                    (f"/calculate?{enc_qs}", f"/calculate/?{enc_qs}"),
                    ("/ravencalc", "/calculate/"),
                    (f"/ravencalc?{enc_qs}", f"/calculate/?{enc_qs}"),
                    ("/ravencalc/", "/calculate/"),
                    (f"/ravencalc/?{enc_qs}", f"/calculate/?{enc_qs}"),
                ):
                    try:
                        no_redir.open(f"{self.base.portal_base}{src_path}", timeout=5)
                        self.fail(f"Expected 301 redirect for {src_path}")
                    except urllib.error.HTTPError as exc:
                        self.assertEqual(exc.code, 301)
                        self.assertEqual(exc.headers.get("Location"), exp_loc)
                with no_redir.open(f"{self.base.portal_base}/calculate/?{enc_qs}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn(b'id="root"', resp.read())

                await cdp.call("Page.navigate", {"url": f"{self.base.portal_base}/ravencalc?{enc_qs}"})
                await cdp.wait_for(
                    f"window.location.pathname === '/calculate/' && window.location.search === '?{enc_qs}'"
                    " && !!document.getElementById('rc-standalone-shell') && !!document.querySelector('.rc-card.is-standalone .rc-expr-input')"
                )
                self.assertEqual(await cdp.eval("document.title"), "RavenCalc — SyMoNeuRaL")

                # Direct refresh on mobile must stay 200 with query & standalone shell intact
                await cdp.call("Page.reload", {"ignoreCache": True})
                await cdp.wait_for(
                    f"window.location.pathname === '/calculate/' && window.location.search === '?{enc_qs}'"
                    " && !!document.getElementById('rc-standalone-shell') && !!document.querySelector('.rc-card.is-standalone .rc-expr-input')"
                )
                self.assertEqual(await cdp.eval("document.title"), "RavenCalc — SyMoNeuRaL")
                await cdp.eval("""(() => {
                  const sel = document.querySelector('.rc-card select[aria-label="RavenCalc Operation"]');
                  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(sel, 'factor');
                  sel.dispatchEvent(new Event('change', { bubbles: true }));
                  const inp = document.querySelector('.rc-card .rc-expr-input');
                  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(inp, 'x**4 - 16');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                  document.querySelector('.rc-card .rc-run-btn').click();
                })()""")
                await cdp.wait_for("document.querySelector('.rc-card .rc-plain-code')?.textContent?.includes('(x - 2)*(x + 2)')")
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)

                # Direct refresh on desktop viewport
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 860, "deviceScaleFactor": 1, "mobile": False})
                await cdp.call("Page.reload", {"ignoreCache": True})
                await cdp.wait_for("window.location.pathname === '/calculate/' && !!document.getElementById('rc-standalone-shell')")
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
                (shots_dir / "ravencalc_mobile_standalone.png").write_bytes(
                    base64.b64decode((await cdp.call("Page.captureScreenshot", {"format": "png"}))["data"])
                )
            finally:
                await self.base._close_page(ws, cdp, tid)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
