#!/usr/bin/env python3
"""Full Stripe sandbox billing lifecycle test — HMAC-signed webhook, streamed
chat debit, idempotent replay, and 402 after exhaustion.

Walks the end-to-end customer journey on isolated temp SQLite databases, with
no live Stripe calls, no GPU, and no real network. The engine is driven in-
process via fastapi.testclient.TestClient against engine.api.app:app.

Lifecycle covered by test_full_sandbox_lifecycle_credit_stream_debit_402_no_extra_charge:
  1. Register a commercial customer (starting balance = 0).
  2. POST /api/billing/webhook with an HMAC-SHA256 signed
     checkout.session.completed payload crediting 20 tokens.
  3. Log in via /api/auth/login (sets symon_session cookie).
  4. Stream one /v1/chat/completions request -> StubStreamingModelHook debits 20.
  5. Replay the exact same webhook payload+signature -> duplicate, no extra credit.
  6. Second /v1/chat/completions -> 402 "Insufficient SymonChat tokens",
     no additional ledger row, balance still 0.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
TESTS_DIR = Path(__file__).resolve().parent
for _p in (TESTS_DIR, API_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

# Env must be set BEFORE importing engine.api.app so module-level singletons,
# constants (STRIPE_ENV_FILE, AUTOLOAD, CHAT_DEFAULT_BACKEND, DB paths) pick
# them up. Each test instance substitutes its own temp DBs on the hooks it
# patches into api_module below.
_TEST_TMP = tempfile.TemporaryDirectory()
_TMP_PATH = Path(_TEST_TMP.name)
_STRIPE_WEBHOOK_SECRET = "whsec_test_sandbox_abc123"

os.environ["SYMON_AUTOLOAD"] = "0"
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "pytorch"
os.environ["SYMON_AUTH_DB"] = str(_TMP_PATH / "auth_bootstrap.sqlite3")
os.environ["SYMON_BILLING_DB"] = str(_TMP_PATH / "billing_bootstrap.sqlite3")
# Point stripe env file at a nonexistent path so no on-disk secrets leak in.
os.environ["SYMON_STRIPE_ENV"] = str(_TMP_PATH / "no_such_stripe.env")
os.environ["STRIPE_WEBHOOK_SECRET"] = _STRIPE_WEBHOOK_SECRET

from fastapi.testclient import TestClient  # noqa: E402

from _stub_api_runner import StubStreamingModelHook  # noqa: E402
from engine.api import app as api_module  # noqa: E402
from engine.api.hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402


class StripeSandboxLifecycleTests(unittest.TestCase):
    """End-to-end: Stripe sandbox checkout -> credit -> stream debit -> 402."""

    @classmethod
    def tearDownClass(cls) -> None:  # noqa: D401
        try:
            _TEST_TMP.cleanup()
        except Exception:
            pass

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.auth = AuthAccessHook(self.tmp / "auth.sqlite3")
        self.billing = BillingLedgerHook(self.tmp / "billing.sqlite3")

        # Patch module-level singletons the FastAPI routes resolve at call time.
        self._orig_auth = api_module.auth_hook
        self._orig_billing = api_module.billing_hook
        self._orig_model = api_module.model_hook
        self._orig_backend = api_module.CHAT_DEFAULT_BACKEND

        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        api_module.model_hook = StubStreamingModelHook(
            prompt_tokens=10, completion_tokens=10
        )
        api_module.CHAT_DEFAULT_BACKEND = "pytorch"

        def _restore() -> None:
            api_module.auth_hook = self._orig_auth
            api_module.billing_hook = self._orig_billing
            api_module.model_hook = self._orig_model
            api_module.CHAT_DEFAULT_BACKEND = self._orig_backend

        self.addCleanup(_restore)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _signed_webhook(
        self,
        *,
        event_id: str,
        session_id: str,
        user_id: int,
        email: str,
        tokens: int,
    ) -> tuple[bytes, str]:
        """Build an HMAC-SHA256 signed Stripe webhook payload + header."""
        payload = json.dumps(
            {
                "id": event_id,
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": session_id,
                        "payment_status": "paid",
                        "amount_total": 500,
                        "customer_email": email,
                        "metadata": {
                            "tokens": str(tokens),
                            "user_id": str(user_id),
                            "email": email,
                        },
                    }
                },
            }
        ).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(
            _STRIPE_WEBHOOK_SECRET.encode("utf-8"),
            f"{ts}.".encode("utf-8") + payload,
            hashlib.sha256,
        ).hexdigest()
        return payload, f"t={ts},v1={sig}"

    @staticmethod
    def _assemble_stream_content(sse_body: str) -> str:
        """Join every `"content":"..."` delta in an SSE body into plain text."""
        parts: list[str] = []
        for raw in sse_body.splitlines():
            line = raw.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload in ("", "[DONE]"):
                continue
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError:
                continue
            for ch in chunk.get("choices") or []:
                delta = ch.get("delta") or {}
                txt = delta.get("content")
                if txt:
                    parts.append(txt)
        return "".join(parts)

    # ------------------------------------------------------------------
    # The one comprehensive lifecycle test
    # ------------------------------------------------------------------
    def test_full_sandbox_lifecycle_credit_stream_debit_402_no_extra_charge(
        self,
    ) -> None:
        email = "qa-sandbox@example.test"
        password = "GoodPass!123"

        # 1. Register the customer; capture user id. Starting balance must be 0.
        _, user = self.auth.register_customer(email, password)
        user_id = int(user["id"])
        self.assertEqual(self.billing.get_balance(user_id, email), 0)

        client = TestClient(api_module.app)

        # 2. HMAC-signed Stripe sandbox checkout webhook -> credit 20 tokens.
        payload, sig_header = self._signed_webhook(
            event_id="evt_test_sandbox_1",
            session_id="cs_test_sandbox_001",
            user_id=user_id,
            email=email,
            tokens=20,
        )
        r = client.post(
            "/api/billing/webhook",
            content=payload,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": sig_header,
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body.get("ok"))
        self.assertFalse(body.get("duplicate"))
        self.assertIsNotNone(body.get("credited"))
        self.assertEqual(self.billing.get_balance(user_id, email), 20)
        purchases = [
            e for e in self.billing.get_ledger(user_id=user_id) if e["kind"] == "purchase"
        ]
        self.assertEqual(len(purchases), 1)
        self.assertEqual(purchases[0]["delta_tokens"], 20)
        self.assertEqual(purchases[0]["stripe_ref"], "cs_test_sandbox_001")

        # 3. Log in via HTTP; TestClient stores the symon_session cookie.
        r = client.post(
            "/api/auth/login", json={"email": email, "password": password}
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn(SESSION_COOKIE_NAME, client.cookies)

        # 4. First streamed chat completion drains all 20 tokens.
        r = client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 32,
                "stream": True,
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        assembled = self._assemble_stream_content(r.text)
        self.assertEqual(assembled, "Stubbed stream reply.")
        self.assertIn('"remaining_tokens": 0', r.text)
        self.assertEqual(self.billing.get_balance(user_id, email), 0)
        usage_rows = [
            e for e in self.billing.get_ledger(user_id=user_id) if e["kind"] == "chat_usage"
        ]
        self.assertEqual(len(usage_rows), 1)
        self.assertEqual(usage_rows[0]["delta_tokens"], -20)

        # 5. Replay the exact same signed webhook -> idempotent, no extra credit.
        r = client.post(
            "/api/billing/webhook",
            content=payload,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": sig_header,
            },
        )
        self.assertEqual(r.status_code, 200, r.text)
        replay = r.json()
        self.assertTrue(replay.get("ok"))
        self.assertTrue(replay.get("duplicate"))
        self.assertIsNone(replay.get("credited"))
        self.assertEqual(self.billing.get_balance(user_id, email), 0)
        purchases_after = [
            e for e in self.billing.get_ledger(user_id=user_id) if e["kind"] == "purchase"
        ]
        self.assertEqual(len(purchases_after), 1)

        # 6. Next chat request -> 402, zero additional charge/debit.
        ledger_before = self.billing.get_ledger(user_id=user_id)
        r = client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "again"}],
                "max_tokens": 32,
                "stream": True,
            },
        )
        self.assertEqual(r.status_code, 402, r.text)
        self.assertIn("Insufficient SymonChat tokens", r.json().get("detail", ""))
        self.assertEqual(self.billing.get_balance(user_id, email), 0)
        ledger_after = self.billing.get_ledger(user_id=user_id)
        self.assertEqual(len(ledger_after), len(ledger_before))

    def test_webhook_bad_signature_returns_401_and_records_nothing(self) -> None:
        """Post a webhook body with a WRONG HMAC signature. The handler must
        return HTTP 401 (so Stripe-side retry logic is well-shaped) and must
        not credit tokens or create a stripe_events / token_ledger row.
        """
        client = TestClient(api_module.app)
        self.addCleanup(client.close)
        # Pre-condition: zero wallets, zero events.
        with self.billing._tx() as db:
            baseline_events_q = db.execute(
                "SELECT COUNT(*) FROM stripe_events"
            ).fetchone()
        baseline_events = baseline_events_q[0] if baseline_events_q else 0

        payload = json.dumps({
            "id": "evt_bad_sig_1",
            "type": "checkout.session.completed",
            "data": {"object": {
                "id": "cs_test_bad_sig_1",
                "payment_status": "paid",
                "amount_total": 500,
                "metadata": {"user_id": "999", "email": "bogus@example.test", "pack_id": "starter"},
            }},
        }).encode("utf-8")
        # Wrong signature on purpose.
        bad_sig = "t=1234567890,v1=0000000000000000000000000000000000000000000000000000000000000000"
        r = client.post(
            "/api/billing/webhook",
            content=payload,
            headers={"Stripe-Signature": bad_sig, "Content-Type": "application/json"},
        )
        self.assertEqual(r.status_code, 401, f"expected 401 on bad signature, got {r.status_code}: {r.text}")
        # Zero rows added.
        with self.billing._tx() as db:
            now_events_q = db.execute(
                "SELECT COUNT(*) FROM stripe_events"
            ).fetchone()
        self.assertEqual(now_events_q[0] if now_events_q else 0, baseline_events,
                         "forged webhook must not create a stripe_events row")

    def test_webhook_missing_signature_returns_401(self) -> None:
        """Webhook POST with NO Stripe-Signature header must also be 401."""
        client = TestClient(api_module.app)
        self.addCleanup(client.close)
        payload = json.dumps({"id": "evt_nosig_1", "type": "checkout.session.completed"}).encode("utf-8")
        r = client.post("/api/billing/webhook", content=payload, headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 401, f"expected 401 on missing signature, got {r.status_code}: {r.text}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
