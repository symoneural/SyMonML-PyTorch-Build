#!/usr/bin/env python3
"""Unit & concurrency tests for atomic Stripe fulfillment and unified chat token metering.

Covers:
  - Concurrent duplicate Stripe Checkout fulfillment -> strictly 1 purchase credit.
  - Unpaid Checkout Session -> 0 credit.
  - Unified backend='cpp' SSE streaming debit -> 1 matching debit, balance=0, next=402.
  - Partial/aborted SSE stream -> 1 partial debit, never bypassed or doubled.
  - Concurrent customer requests at small positive balance -> 1 succeeds, 2nd returns 402.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402


class _FakeLlamaHandler(BaseHTTPRequestHandler):
    delay_sec = 0.0
    prompt_tokens = 12
    completion_tokens = 8

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/v1/models":
            body = json.dumps({"data": [{"id": "symon-test-fake"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            chunks = [
                {"id": "c1", "model": "symon-test-model", "choices": [{"index": 0, "delta": {"content": "Hello "}, "finish_reason": None}]},
                {"id": "c1", "model": "symon-test-model", "choices": [{"index": 0, "delta": {"content": "Ben!"}, "finish_reason": None}]},
                {
                    "id": "c1",
                    "model": "symon-test-model",
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": self.prompt_tokens,
                        "completion_tokens": self.completion_tokens,
                        "total_tokens": self.prompt_tokens + self.completion_tokens,
                    },
                },
            ]
            for ch in chunks:
                if self.delay_sec:
                    time.sleep(self.delay_sec)
                try:
                    self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except BrokenPipeError:
                    return
            try:
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            except BrokenPipeError:
                return
            return
        resp = {
            "id": "c1",
            "model": "symon-test-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello Ben!"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens,
            },
        }
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class AtomicBillingAndMeteringTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.billing = BillingLedgerHook(self.tmp / "billing.sqlite3")
        self.auth = AuthAccessHook(self.tmp / "auth.sqlite3")

    def test_atomic_concurrent_stripe_fulfillment_credits_exactly_once(self) -> None:
        session_obj = {
            "id": "cs_test_atomic_001",
            "payment_status": "paid",
            "amount_total": 500,
            "client_reference_id": "42",
            "metadata": {
                "user_id": "42",
                "email": "qa-atomic@example.test",
                "pack_id": "starter",
                "tokens": "250000",
            },
        }
        barrier = threading.Barrier(10)
        results: list[dict] = []
        lock = threading.Lock()

        def worker(idx: int) -> None:
            barrier.wait()
            ev_id = f"evt_concurrent_{idx}" if idx % 2 == 0 else ""
            res = self.billing.fulfill_checkout_session_object(
                session_obj,
                event_id=ev_id,
                event_type="checkout.session.completed" if ev_id else "checkout.session.verify",
            )
            with lock:
                results.append(res)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        credited = [r for r in results if r.get("credited") is not None]
        self.assertEqual(len(credited), 1)
        wallet = self.billing.get_wallet(42, "qa-atomic@example.test")
        self.assertEqual(wallet["balance_tokens"], 250_000)
        self.assertEqual(wallet["lifetime_purchased"], 250_000)
        purchases = [e for e in self.billing.get_ledger(user_id=42) if e["kind"] == "purchase"]
        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0]["stripe_ref"], "cs_test_atomic_001")

    def test_unpaid_session_does_not_credit(self) -> None:
        obj = {
            "id": "cs_test_unpaid_001",
            "payment_status": "unpaid",
            "metadata": {"user_id": "77", "email": "qa-unpaid@example.test", "pack_id": "starter", "tokens": "250000"},
        }
        res = self.billing.fulfill_checkout_session_object(obj, event_id="evt_unpaid_1")
        self.assertIsNone(res["credited"])
        self.assertEqual(self.billing.get_balance(77, "qa-unpaid@example.test"), 0)

    def test_signed_webhook_idempotency(self) -> None:
        secret = "whsec_test_local_secret"
        old = os.environ.get("STRIPE_WEBHOOK_SECRET")
        os.environ["STRIPE_WEBHOOK_SECRET"] = secret
        try:
            payload = json.dumps(
                {
                    "id": "evt_test_sig_1",
                    "type": "checkout.session.completed",
                    "data": {
                        "object": {
                            "id": "cs_test_sig_1",
                            "payment_status": "paid",
                            "amount_total": 500,
                            "metadata": {
                                "user_id": "88",
                                "email": "qa-sig@example.test",
                                "pack_id": "starter",
                                "tokens": "250000",
                            },
                        }
                    },
                }
            ).encode("utf-8")
            ts = str(int(time.time()))
            sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + payload, hashlib.sha256).hexdigest()
            hdr = f"t={ts},v1={sig}"
            r1 = self.billing.process_webhook_event(payload, hdr)
            r2 = self.billing.process_webhook_event(payload, hdr)
            self.assertFalse(r1["duplicate"])
            self.assertTrue(r2["duplicate"])
            self.assertEqual(self.billing.get_balance(88, "qa-sig@example.test"), 250_000)
        finally:
            if old is None:
                os.environ.pop("STRIPE_WEBHOOK_SECRET", None)
            else:
                os.environ["STRIPE_WEBHOOK_SECRET"] = old

    def test_cpp_streaming_debit_partial_stream_and_concurrent_402(self) -> None:
        # Spin up fake llama-server on an ephemeral localhost port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            fake_port = s.getsockname()[1]

        _FakeLlamaHandler.delay_sec = 0.05
        server = ThreadingHTTPServer(("127.0.0.1", fake_port), _FakeLlamaHandler)
        t_srv = threading.Thread(target=server.serve_forever, daemon=True)
        t_srv.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        old_env = {
            k: os.environ.get(k)
            for k in ("SYMON_AUTOLOAD", "CPP_BASE_URL", "SYMON_CHAT_DEFAULT_BACKEND", "SYMON_CHAT_MODEL_LABEL")
        }
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{fake_port}"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        os.environ["SYMON_CHAT_MODEL_LABEL"] = "Symon-322M-Instruct (Test Fixture)"

        from engine.api import app as api_module  # noqa: E402

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        orig_backend, orig_label = api_module.CHAT_DEFAULT_BACKEND, api_module.CHAT_MODEL_LABEL
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        api_module.CHAT_DEFAULT_BACKEND = "cpp"
        api_module.CHAT_MODEL_LABEL = "Symon-322M-Instruct (Test Fixture)"

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.billing_hook = orig_bill
            api_module.CHAT_DEFAULT_BACKEND = orig_backend
            api_module.CHAT_MODEL_LABEL = orig_label
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.addCleanup(_restore)

        token, user = self.auth.register_customer("qa-cpp@example.test", "StrongPass!123")
        self.billing.credit_tokens(user_id=user["id"], email=user["email"], tokens=20, kind="admin_grant", note="seed")

        # 1. Two concurrent streaming requests at balance=20 -> 1 succeeds (-20 -> 0), 2nd gets HTTP 402!
        statuses: list[int] = []
        bodies: list[str] = []
        lock = threading.Lock()
        barrier = threading.Barrier(2)

        def send_stream() -> None:
            c = TestClient(api_module.app)
            c.cookies.set("symon_session", token)
            barrier.wait()
            r = c.post(
                "/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "hi"}], "stream": True},
            )
            with lock:
                statuses.append(r.status_code)
                bodies.append(r.text)

        t1 = threading.Thread(target=send_stream)
        t2 = threading.Thread(target=send_stream)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(sorted(statuses), [200, 402])
        ok_body = bodies[statuses.index(200)]
        self.assertIn("Hello ", ok_body)
        self.assertIn("Ben!", ok_body)
        self.assertIn('"remaining_tokens": 0', ok_body)
        self.assertEqual(self.billing.get_balance(user["id"]), 0)
        usage_rows = [e for e in self.billing.get_ledger(user_id=user["id"]) if e["kind"] == "chat_usage"]
        self.assertEqual(len(usage_rows), 1)
        self.assertEqual(usage_rows[0]["delta_tokens"], -20)

        # 2. Partial/aborted stream still records exactly 1 debit
        self.billing.credit_tokens(user_id=user["id"], email=user["email"], tokens=50, kind="admin_grant", note="seed2")
        client = TestClient(api_module.app)
        client.cookies.set("symon_session", token)
        with client.stream(
            "POST",
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "abort me"}], "stream": True},
        ) as resp:
            self.assertEqual(resp.status_code, 200)
            for line in resp.iter_lines():
                if "Hello " in line:
                    break  # abort mid-stream!
        usage_rows_after = [e for e in self.billing.get_ledger(user_id=user["id"]) if e["kind"] == "chat_usage"]
        self.assertEqual(len(usage_rows_after), 2)
        self.assertLess(self.billing.get_balance(user["id"]), 50)

    def test_image_generate_atomic_reservation_refund_and_idempotency(self) -> None:
        from unittest import mock
        from engine.api import app as api_module  # noqa: E402
        from engine.app.sigils import render as sigils_render  # noqa: E402

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.billing_hook = orig_bill

        self.addCleanup(_restore)

        token, user = self.auth.register_customer("qa-img@example.test", "StrongPass!123")
        self.billing.credit_tokens(user_id=user["id"], email=user["email"], tokens=300, kind="admin_grant", note="seed")

        client = TestClient(api_module.app)
        client.cookies.set("symon_session", token)
        headers = {"Origin": "https://symoneural.com"}

        # 1. Underfunded balance (< 500 tokens) returns HTTP 402
        with mock.patch.object(sigils_render, "weights_present", return_value=True):
            r402 = client.post("/api/images/generate", json={"prompt": "neon badge"}, headers=headers)
        self.assertEqual(r402.status_code, 402)
        self.assertEqual(self.billing.get_balance(user["id"]), 300)

        # 2. Credit to 700, simulate GPU Busy (503) -> full refund of 500 hold
        self.billing.credit_tokens(user_id=user["id"], email=user["email"], tokens=400, kind="admin_grant", note="topup")

        async def _busy_run(argv):
            raise sigils_render.Busy("busy fixture")

        with mock.patch.object(sigils_render, "weights_present", return_value=True), mock.patch.object(
            sigils_render, "run", side_effect=_busy_run
        ):
            r503 = client.post("/api/images/generate", json={"prompt": "neon badge", "idempotency_key": "img-busy-1"}, headers=headers)
        self.assertEqual(r503.status_code, 503)
        self.assertEqual(self.billing.get_balance(user["id"]), 700)

        # 3. Successful 768px render charges 500 once; same idempotency_key returns 409; 1024px HD requires 750
        orig_renders = sigils_render.RENDERS
        sigils_render.RENDERS = self.tmp / "renders"
        sigils_render.RENDERS.mkdir(parents=True, exist_ok=True)
        self.addCleanup(setattr, sigils_render, "RENDERS", orig_renders)

        async def _ok_run(argv):
            out_idx = argv.index("-o") + 1
            out_path = Path(argv[out_idx])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(b"\x89PNG\r\n\x1a\n")
            return 0, b"", 0.01, 0.05

        with mock.patch.object(sigils_render, "weights_present", return_value=True), mock.patch.object(
            sigils_render, "run", side_effect=_ok_run
        ), mock.patch.object(sigils_render, "build_argv", side_effect=lambda p, out, s, steps, size: ["-o", str(out)]):
            r_ok = client.post("/api/images/generate", json={"prompt": "neon badge", "idempotency_key": "img-idem-1"}, headers=headers)
            r_dup = client.post("/api/images/generate", json={"prompt": "neon badge", "idempotency_key": "img-idem-1"}, headers=headers)
            # Remaining balance is 200 -> 1024px (750 tokens) returns 402; top up to 900 and charge 750
            self.assertEqual(client.post("/api/images/generate", json={"prompt": "hd", "size": 1024}, headers=headers).status_code, 402)
            self.billing.credit_tokens(user_id=user["id"], email=user["email"], tokens=700, kind="admin_grant", note="topup2")
            r_hd = client.post("/api/images/generate", json={"prompt": "hd", "size": 1024, "idempotency_key": "img-hd-1"}, headers=headers)

        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["tokens_charged"], 500)
        self.assertEqual(r_ok.json()["remaining_tokens"], 200)
        self.assertEqual(r_dup.status_code, 409)
        self.assertEqual(r_hd.status_code, 200)
        self.assertEqual(r_hd.json()["tokens_charged"], 750)
        self.assertEqual(self.billing.get_balance(user["id"]), 150)

    def test_chat_idempotency_and_phase1_mcp_token_metering(self) -> None:
        from unittest import mock
        from engine.api import app as api_module  # noqa: E402

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            fake_port = s.getsockname()[1]

        _FakeLlamaHandler.delay_sec = 0.0
        server = ThreadingHTTPServer(("127.0.0.1", fake_port), _FakeLlamaHandler)
        t_srv = threading.Thread(target=server.serve_forever, daemon=True)
        t_srv.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        old_base = os.environ.get("CPP_BASE_URL")
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{fake_port}"
        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        orig_backend = api_module.CHAT_DEFAULT_BACKEND
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        api_module.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.billing_hook = orig_bill
            api_module.CHAT_DEFAULT_BACKEND = orig_backend
            if old_base is None:
                os.environ.pop("CPP_BASE_URL", None)
            else:
                os.environ["CPP_BASE_URL"] = old_base

        self.addCleanup(_restore)

        token, user = self.auth.register_customer("qa-mcp-bill@example.test", "StrongPass!123")
        self.billing.credit_tokens(user_id=user["id"], email=user["email"], tokens=100, kind="admin_grant", note="seed")

        client = TestClient(api_module.app)
        client.cookies.set("symon_session", token)
        headers = {"Origin": "https://symoneural.com"}

        mcp_stub = {
            "handled_by_mcp": True,
            "tool_executions": [{"execution_id": "mcp_test_1", "connector_id": "mcp_ref_time", "status": "ok"}],
            "prepared_payload": {
                "messages": [{"role": "user", "content": "What time is it right now?"}],
                "stream": False,
                "backend": "cpp",
            },
            "direct_response": None,
            "telemetry": {
                "mcp_invoked": True,
                "phase1_prompt_tokens": 11,
                "phase1_completion_tokens": 4,
            },
        }

        def _fake_orch(*args, **kwargs):
            return mcp_stub

        with mock.patch.object(api_module, "run_model_controlled_mcp", side_effect=_fake_orch):
            r1 = client.post(
                "/v1/chat/completions",
                json={
                    "messages": [{"role": "user", "content": "What time is it right now?"}],
                    "stream": False,
                    "backend": "cpp",
                    "use_open_mcp": True,
                    "idempotency_key": "chat-idem-1",
                },
                headers=headers,
            )
            r_dup = client.post(
                "/v1/chat/completions",
                json={
                    "messages": [{"role": "user", "content": "What time is it right now?"}],
                    "stream": False,
                    "backend": "cpp",
                    "use_open_mcp": True,
                    "idempotency_key": "chat-idem-1",
                },
                headers=headers,
            )

        self.assertEqual(r1.status_code, 200)
        usage = r1.json()["usage"]
        # FakeLlama emits prompt=12, completion=8; Phase-1 adds 11+4 => total 35 tokens
        self.assertEqual(usage["total_tokens"], 35)
        self.assertEqual(self.billing.get_balance(user["id"]), 65)
        self.assertEqual(r_dup.status_code, 409)
        self.assertEqual(self.billing.get_balance(user["id"]), 65)

    def test_csrf_same_origin_guard_and_cors_allowlist(self) -> None:
        from engine.api import app as api_module  # noqa: E402

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.billing_hook = orig_bill

        self.addCleanup(_restore)

        token, _user = self.auth.register_customer("qa-csrf@example.test", "StrongPass!123")
        client = TestClient(api_module.app)
        client.cookies.set("symon_session", token)

        # Cross-site cookie mutation rejected by CSRF guard
        r_cross = client.post(
            "/api/images/generate",
            json={"prompt": "evil"},
            headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(r_cross.status_code, 403)

        # CORS preflight reflects only allowlisted origins
        r_pref_evil = client.options(
            "/v1/chat/completions",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        self.assertNotEqual(r_pref_evil.headers.get("access-control-allow-origin"), "https://evil.example")

        r_pref_ok = client.options(
            "/v1/chat/completions",
            headers={"Origin": "https://symoneural.com", "Access-Control-Request-Method": "POST"},
        )
        self.assertEqual(r_pref_ok.headers.get("access-control-allow-origin"), "https://symoneural.com")

    def test_ultra_multiplier_refund_clawback_and_stripe_readiness(self) -> None:
        from engine.api import app as api_module  # noqa: E402

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.billing_hook = orig_bill

        self.addCleanup(_restore)

        # 1. Revised TOKEN_PACKS reflect approved commercial tiers
        packs = {p["id"]: p for p in self.billing.list_packs()}
        self.assertEqual((packs["starter"]["price_cents"], packs["starter"]["tokens"]), (900, 350_000))
        self.assertEqual((packs["pro"]["price_cents"], packs["pro"]["tokens"]), (2400, 1_200_000))
        self.assertEqual((packs["power"]["price_cents"], packs["power"]["tokens"]), (5900, 3_500_000))

        # 2. Ultra 1.5x billing multiplier applies cleanly over cpp stream/non-stream
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            fake_port = s.getsockname()[1]

        _FakeLlamaHandler.delay_sec = 0.0
        server = ThreadingHTTPServer(("127.0.0.1", fake_port), _FakeLlamaHandler)
        t_srv = threading.Thread(target=server.serve_forever, daemon=True)
        t_srv.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        old_base = os.environ.get("CPP_BASE_URL")
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{fake_port}"
        orig_backend = api_module.CHAT_DEFAULT_BACKEND
        api_module.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore_cpp() -> None:
            api_module.CHAT_DEFAULT_BACKEND = orig_backend
            if old_base is None:
                os.environ.pop("CPP_BASE_URL", None)
            else:
                os.environ["CPP_BASE_URL"] = old_base

        self.addCleanup(_restore_cpp)

        tok, u = self.auth.register_customer("ultra-mult@example.test", "StrongPass!123")
        self.billing.credit_tokens(user_id=u["id"], email=u["email"], tokens=100, kind="admin_grant", note="seed")
        c = TestClient(api_module.app)
        c.cookies.set("symon_session", tok)
        r_ultra = c.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "Reason carefully"}],
                "backend": "cpp",
                "stream": False,
                "reasoning_enabled": True,
                "reasoning_effort": "ultra",
                "use_open_mcp": False,
            },
            headers={"Origin": "https://symoneural.com"},
        )
        self.assertEqual(r_ultra.status_code, 200)
        u_obj = r_ultra.json()["usage"]
        # FakeLlama outputs 12+8 = 20 raw tokens -> 1.5x Ultra = 30 billed tokens
        self.assertEqual(u_obj["total_tokens"], 20)
        self.assertEqual(u_obj["billed_tokens"], 30)
        self.assertEqual(u_obj["reasoning_multiplier"], 1.5)
        self.assertEqual(self.billing.get_balance(u["id"]), 70)

        # 3. Signed charge.refunded webhook claws back remaining tokens idempotently
        secret = "whsec_refund_test"
        old_wh = os.environ.get("STRIPE_WEBHOOK_SECRET")
        old_key = os.environ.get("STRIPE_API_KEY")
        os.environ["STRIPE_WEBHOOK_SECRET"] = secret
        os.environ["STRIPE_API_KEY"] = "rk_live_dummy_for_check"
        self.addCleanup(lambda: os.environ.__setitem__("STRIPE_WEBHOOK_SECRET", old_wh) if old_wh is not None else os.environ.pop("STRIPE_WEBHOOK_SECRET", None))
        self.addCleanup(lambda: os.environ.__setitem__("STRIPE_API_KEY", old_key) if old_key is not None else os.environ.pop("STRIPE_API_KEY", None))

        # Test-mode webhook event MUST be rejected while rk_live_ is active!
        ts = str(int(time.time()))
        test_ev = json.dumps({"id": "evt_test_reject", "type": "charge.refunded", "livemode": False, "data": {"object": {}}}).encode()
        sig_t = hmac.new(secret.encode(), f"{ts}.".encode() + test_ev, hashlib.sha256).hexdigest()
        with self.assertRaises(PermissionError):
            self.billing.process_webhook_event(test_ev, f"t={ts},v1={sig_t}")

        # Purchase with payment_intent -> refund 100% -> claws back remaining balance cleanly without going negative
        os.environ.pop("STRIPE_API_KEY", None)
        paid_ev = json.dumps({
            "id": "evt_paid_pi_1",
            "type": "checkout.session.completed",
            "data": {"object": {"id": "cs_pi_1", "payment_intent": "pi_refund_1", "payment_status": "paid", "amount_total": 900,
                                "metadata": {"user_id": str(u["id"]), "email": u["email"], "pack_id": "starter", "tokens": "1000"}}},
        }).encode()
        sig_p = hmac.new(secret.encode(), f"{ts}.".encode() + paid_ev, hashlib.sha256).hexdigest()
        self.billing.process_webhook_event(paid_ev, f"t={ts},v1={sig_p}")
        self.assertEqual(self.billing.get_balance(u["id"]), 1070)

        refund_ev = json.dumps({
            "id": "evt_ref_1",
            "type": "charge.refunded",
            "data": {"object": {"id": "ch_1", "payment_intent": "pi_refund_1", "amount_refunded": 900}},
        }).encode()
        sig_r = hmac.new(secret.encode(), f"{ts}.".encode() + refund_ev, hashlib.sha256).hexdigest()
        r_ref1 = self.billing.process_webhook_event(refund_ev, f"t={ts},v1={sig_r}")
        r_ref2 = self.billing.process_webhook_event(refund_ev, f"t={ts},v1={sig_r}")
        self.assertFalse(r_ref1["duplicate"])
        self.assertTrue(r_ref2["duplicate"])
        self.assertEqual(r_ref1["clawed_back"], 1000)
        self.assertEqual(self.billing.get_balance(u["id"]), 70)

        # 4. Admin stripe-readiness RBAC & report check
        own_tok, _ = self.auth.register_customer("own-readiness@symoneural.com", "StrongPass!123")
        with self.auth._connect() as conn:
            conn.execute("UPDATE users SET role='owner' WHERE email='own-readiness@symoneural.com'")
        self.assertEqual(c.get("/api/admin/billing/stripe-readiness").status_code, 403)
        c_own = TestClient(api_module.app)
        c_own.cookies.set("symon_session", own_tok)
        rd = c_own.get("/api/admin/billing/stripe-readiness")
        self.assertEqual(rd.status_code, 200)
        self.assertIn("blocking_prerequisites", rd.json())
        self.assertTrue(rd.json()["refund_dispute_clawback_supported"])

    def test_08_security_headers_and_login_rate_limiting(self) -> None:
        from fastapi.testclient import TestClient
        from engine.api import app as api_module

        portal_dir = str(REPO_ROOT / "portal")
        if portal_dir not in sys.path:
            sys.path.insert(0, portal_dir)
        import flask_app as portal_module

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        self.addCleanup(setattr, api_module, "auth_hook", orig_auth)
        self.addCleanup(setattr, api_module, "billing_hook", orig_bill)

        from tests._browser_harness import ensure_test_web_dist

        orig_dist = portal_module.WEB_DIST_DIR
        tmp_dist = tempfile.TemporaryDirectory(prefix="symon-bill-dist-")
        self.addCleanup(tmp_dist.cleanup)
        portal_module.WEB_DIST_DIR = ensure_test_web_dist(REPO_ROOT, Path(tmp_dist.name) / "dist")
        self.addCleanup(setattr, portal_module, "WEB_DIST_DIR", orig_dist)

        _, u = self.auth.register_customer("rl-check@example.com", "StrongPass!123")
        with TestClient(api_module.app) as client:
            me = client.get("/api/auth/me")
            self.assertEqual(me.status_code, 200)
            self.assertEqual(me.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(me.headers.get("referrer-policy"), "strict-origin-when-cross-origin")
            self.assertIn("no-store", (me.headers.get("cache-control") or "").lower())

            for _ in range(10):
                bad = client.post(
                    "/api/auth/login",
                    json={"email": u["email"], "password": "WrongPassword999!"},
                )
                self.assertEqual(bad.status_code, 401)

            blocked = client.post(
                "/api/auth/login",
                json={"email": u["email"], "password": "StrongPass!123"},
            )
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("retry-after", blocked.headers)

        with portal_module.app.test_client() as pclient:
            resp = pclient.get("/pricing/")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
            self.assertIn("frame-ancestors 'none'", resp.headers.get("Content-Security-Policy", ""))

    def test_09_sigils_and_voice_auth_billing_guard(self) -> None:
        from fastapi.testclient import TestClient
        from engine.api import app as api_module

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        self.addCleanup(setattr, api_module, "auth_hook", orig_auth)
        self.addCleanup(setattr, api_module, "billing_hook", orig_bill)

        _, u = self.auth.register_customer("sigil-guard@example.com", "StrongPass!123")
        raw_key = self.auth.create_customer_api_token(u["id"], "sigil-key")["token"]
        with TestClient(api_module.app) as client:
            self.assertEqual(client.post("/api/sigils/render", json={"prompt": "phoenix"}).status_code, 401)
            self.assertEqual(client.post("/api/sigils/from-image", json={"image_base64": "e30="}).status_code, 401)
            self.assertEqual(client.post("/api/voice/speak", json={"text": "hi"}).status_code, 401)

            hdrs = {"Authorization": f"Bearer {raw_key}"}
            # 0 tokens -> 402 Insufficient Tokens
            r402 = client.post("/api/sigils/render", json={"prompt": "phoenix"}, headers=hdrs)
            self.assertEqual(r402.status_code, 402)
            # Funded -> fails downstream with 400 (bad b64) or 503 (no weights) -> must refund atomically!
            self.billing.credit_tokens(user_id=u["id"], email=u["email"], tokens=600, kind="admin_grant")
            r_bad = client.post("/api/sigils/from-image", json={"image_base64": "!!!"}, headers=hdrs)
            self.assertGreaterEqual(r_bad.status_code, 400)
            self.assertEqual(self.billing.get_balance(u["id"]), 600)

    def test_10_pro_monthly_subscription_checkout_webhooks_and_portal(self) -> None:
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from engine.api import app as api_module

        orig_auth, orig_bill = api_module.auth_hook, api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        self.addCleanup(setattr, api_module, "auth_hook", orig_auth)
        self.addCleanup(setattr, api_module, "billing_hook", orig_bill)

        # 1. All 4 packs returned cleanly with billing_mode & zero "fee drag" copy
        packs = {p["id"]: p for p in self.billing.list_packs()}
        self.assertEqual(list(packs.keys()), ["starter", "pro", "power", "pro_monthly"])
        self.assertEqual(packs["pro_monthly"]["price_cents"], 1900)
        self.assertEqual(packs["pro_monthly"]["tokens"], 900_000)
        self.assertEqual(packs["pro_monthly"]["billing_mode"], "subscription")
        for p in packs.values():
            self.assertNotIn("fee drag", (p.get("description") or "").lower())

        tok, u = self.auth.register_customer("pro-sub@example.test", "StrongPass!123")
        captured_forms: list[tuple[str, dict]] = []

        class _FakeResp:
            def __init__(self, obj: dict) -> None:
                self._raw = json.dumps(obj).encode("utf-8")

            def read(self) -> bytes:
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=20):
            url = req.full_url
            if "checkout/sessions" in url:
                form = dict(urllib.parse.parse_qsl(req.data.decode("utf-8")))
                captured_forms.append((url, form))
                return _FakeResp({"id": "cs_sub_001", "url": "https://checkout.stripe.test/c/sub_001"})
            if "billing_portal/sessions" in url:
                form = dict(urllib.parse.parse_qsl(req.data.decode("utf-8")))
                captured_forms.append((url, form))
                return _FakeResp({"id": "bps_001", "url": "https://billing.stripe.test/p/bps_001"})
            return _FakeResp({"data": []})

        secret = "whsec_sub_lifecycle"
        old_env = {k: os.environ.get(k) for k in ("STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET")}
        os.environ["STRIPE_API_KEY"] = "rk_live_dummy_sub_test"
        os.environ["STRIPE_WEBHOOK_SECRET"] = secret

        def _restore_env() -> None:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.addCleanup(_restore_env)

        import urllib.parse
        import urllib.request

        with TestClient(api_module.app) as client, patch.object(urllib.request, "urlopen", side_effect=_fake_urlopen):
            client.cookies.set("symon_session", tok)

            # 2. Checkout creates subscription session (no payment_method_types!)
            r_ck = client.post(
                "/api/billing/checkout",
                json={"pack_id": "pro_monthly"},
                headers={"Origin": "https://symoneural.com"},
            )
            self.assertEqual(r_ck.status_code, 200, r_ck.text)
            ck_form = captured_forms[0][1]
            self.assertEqual(ck_form["mode"], "subscription")
            self.assertNotIn("payment_method_types[0]", ck_form)
            self.assertEqual(ck_form["subscription_data[metadata][pack_id]"], "pro_monthly")
            self.assertEqual(ck_form["subscription_data[metadata][user_id]"], str(u["id"]))

            # 3. Initial checkout.session.completed + initial invoice.paid must credit 900,000 ONCE (zero double-credit!)
            def _signed_ev(ev: dict) -> tuple[bytes, str]:
                raw = json.dumps(ev).encode("utf-8")
                ts = str(int(time.time()))
                sig = hmac.new(secret.encode("utf-8"), f"{ts}.".encode("utf-8") + raw, hashlib.sha256).hexdigest()
                return raw, f"t={ts},v1={sig}"

            ev_cs = {
                "id": "evt_sub_cs_1",
                "type": "checkout.session.completed",
                "livemode": True,
                "data": {
                    "object": {
                        "id": "cs_sub_001",
                        "mode": "subscription",
                        "payment_status": "paid",
                        "amount_total": 1900,
                        "customer": "cus_sub_001",
                        "subscription": "sub_001",
                        "invoice": "in_sub_001",
                        "metadata": {
                            "user_id": str(u["id"]),
                            "email": u["email"],
                            "pack_id": "pro_monthly",
                            "tokens": "900000",
                        },
                    }
                },
            }
            p1, s1 = _signed_ev(ev_cs)
            r1 = client.post("/api/billing/webhook", content=p1, headers={"Stripe-Signature": s1})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(self.billing.get_balance(u["id"]), 900_000)

            # Same initial invoice via invoice.paid must be deduplicated cleanly!
            ev_in1 = {
                "id": "evt_sub_in_1",
                "type": "invoice.paid",
                "livemode": True,
                "data": {
                    "object": {
                        "id": "in_sub_001",
                        "paid": True,
                        "status": "paid",
                        "billing_reason": "subscription_create",
                        "amount_paid": 1900,
                        "customer": "cus_sub_001",
                        "subscription": "sub_001",
                        "payment_intent": "pi_sub_001",
                    }
                },
            }
            p2, s2 = _signed_ev(ev_in1)
            r2 = client.post("/api/billing/webhook", content=p2, headers={"Stripe-Signature": s2})
            self.assertEqual(r2.status_code, 200)
            self.assertTrue(r2.json()["duplicate"])
            self.assertEqual(self.billing.get_balance(u["id"]), 900_000)

            # Active subscription blocks duplicate checkout and enables Stripe Customer Portal
            r_dup_sub = client.post(
                "/api/billing/checkout",
                json={"pack_id": "pro_monthly"},
                headers={"Origin": "https://symoneural.com"},
            )
            self.assertEqual(r_dup_sub.status_code, 400)

            bal = client.get("/api/billing/balance").json()
            self.assertTrue(bal["subscription"]["active"])
            self.assertEqual(bal["subscription"]["subscription_id"], "sub_001")

            r_portal = client.post("/api/billing/portal", headers={"Origin": "https://symoneural.com"})
            self.assertEqual(r_portal.status_code, 200)
            self.assertEqual(r_portal.json()["portal_url"], "https://billing.stripe.test/p/bps_001")

            # 4. Month-2 renewal invoice.paid credits +900,000 via object-graph customer/sub lookup
            ev_in2 = {
                "id": "evt_sub_in_2",
                "type": "invoice.paid",
                "livemode": True,
                "data": {
                    "object": {
                        "id": "in_sub_002",
                        "paid": True,
                        "status": "paid",
                        "billing_reason": "subscription_cycle",
                        "amount_paid": 1900,
                        "customer": "cus_sub_001",
                        "subscription": "sub_001",
                        "payment_intent": "pi_sub_002",
                    }
                },
            }
            p3, s3 = _signed_ev(ev_in2)
            r3 = client.post("/api/billing/webhook", content=p3, headers={"Stripe-Signature": s3})
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(self.billing.get_balance(u["id"]), 1_800_000)

            # 5. Subscription cancellation marks status canceled cleanly
            ev_del = {
                "id": "evt_sub_del_1",
                "type": "customer.subscription.deleted",
                "livemode": True,
                "data": {"object": {"id": "sub_001", "customer": "cus_sub_001", "status": "canceled"}},
            }
            p4, s4 = _signed_ev(ev_del)
            self.assertEqual(client.post("/api/billing/webhook", content=p4, headers={"Stripe-Signature": s4}).status_code, 200)
            self.assertFalse(self.billing.get_active_subscription(u["id"])["active"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
