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
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from hooks.auth_hook import AuthAccessHook  # noqa: E402
from hooks.billing_hook import BillingLedgerHook  # noqa: E402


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

        import app as api_module  # noqa: E402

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
