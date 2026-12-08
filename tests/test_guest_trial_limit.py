#!/usr/bin/env python3
"""Server-side 3-shot guest chat trial enforcement tests.

Covers:
  - POST /api/chat/guest succeeds for the first GUEST_MAX_TURNS calls and the
    N+1-th returns HTTP 402 with the documented error message.
  - GET /api/chat/guest-status reports monotonically decreasing `remaining`
    after each successful POST.
  - The final SSE `usage` chunk exposes `guest_remaining` matching
    `GUEST_MAX_TURNS - used`.
  - The `symon_guest` cookie is set on first call and persists across calls.

All CPU-only, zero-GPU, zero-live-service: env vars are set BEFORE importing
the FastAPI app and api_module.model_hook is replaced with the deterministic
StubStreamingModelHook from tests/_stub_api_runner.py.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))


class GuestTrialLimitTests(unittest.TestCase):
    api_module = None
    orig_model_hook = None
    orig_env: dict[str, str | None] = {}
    tmp_auth_db: str = ""
    tmp_billing_db: str = ""

    @classmethod
    def setUpClass(cls) -> None:
        # Env MUST be set BEFORE importing engine.api.app so ModelRuntimeHook /
        # AuthAccessHook / BillingLedgerHook pick up the test-only DBs and no
        # autoload / GPU is attempted.
        cls.tmp_auth_db = tempfile.mktemp(suffix=".sqlite3", prefix="guest_auth_")
        cls.tmp_billing_db = tempfile.mktemp(suffix=".sqlite3", prefix="guest_billing_")
        env_overrides = {
            "SYMON_AUTOLOAD": "0",
            "CUDA_VISIBLE_DEVICES": "",
            "SYMON_CHAT_DEFAULT_BACKEND": "pytorch",
            "SYMON_AUTH_DB": cls.tmp_auth_db,
            "SYMON_BILLING_DB": cls.tmp_billing_db,
            "SYMON_STUB_DELTA_DELAY_MS": "0",
        }
        cls.orig_env = {k: os.environ.get(k) for k in env_overrides}
        for k, v in env_overrides.items():
            os.environ[k] = v

        # Import app only after env is set.
        import app as api_module  # noqa: E402

        from _stub_api_runner import StubStreamingModelHook  # noqa: E402

        cls.api_module = api_module
        cls.orig_model_hook = api_module.model_hook
        api_module.model_hook = StubStreamingModelHook()

        # Importing TestClient here keeps setUpClass fast if import fails.
        from fastapi.testclient import TestClient  # noqa: E402

        cls._TestClient = TestClient

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.api_module is not None and cls.orig_model_hook is not None:
            cls.api_module.model_hook = cls.orig_model_hook
        for k, v in cls.orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for path in (cls.tmp_auth_db, cls.tmp_billing_db):
            try:
                if path and os.path.isfile(path):
                    os.unlink(path)
            except OSError:
                pass

    def setUp(self) -> None:
        # Reset the module-level guest-usage bucket so tests are independent.
        with self.api_module._GUEST_LOCK:
            self.api_module._GUEST_USAGE.clear()
        self.client = self._TestClient(self.api_module.app)

    def tearDown(self) -> None:
        self.client.close()

    # --- helpers --------------------------------------------------------

    @staticmethod
    def _guest_payload(nth: int) -> dict:
        return {
            "messages": [{"role": "user", "content": f"hi {nth}"}],
            "stream": True,
            "max_tokens": 32,
            "temperature": 0.0,
        }

    @staticmethod
    def _sse_chunks(body: str) -> list[dict]:
        out: list[dict] = []
        for line in body.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[len("data:"):].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                out.append(json.loads(payload))
            except json.JSONDecodeError:
                continue
        return out

    # --- tests ----------------------------------------------------------

    def test_three_guest_turns_succeed_fourth_gets_402(self) -> None:
        limit = self.api_module.GUEST_MAX_TURNS
        self.assertGreaterEqual(limit, 1)

        prev_remaining = limit + 1
        for turn in range(1, limit + 1):
            resp = self.client.post("/api/chat/guest", json=self._guest_payload(turn))
            self.assertEqual(resp.status_code, 200, msg=f"turn {turn}: {resp.text!r}")
            # Each delta ships as a separate SSE frame; concatenate the
            # delta.content fields to recover the full assistant text.
            full_text = "".join(
                ((c.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                for c in self._sse_chunks(resp.text)
            )
            self.assertIn("Stubbed stream reply.", full_text, msg=f"turn {turn}: {resp.text!r}")

            status = self.client.get("/api/chat/guest-status")
            self.assertEqual(status.status_code, 200)
            sj = status.json()
            self.assertEqual(sj["limit"], limit)
            self.assertEqual(sj["used"], turn)
            self.assertEqual(sj["remaining"], limit - turn)
            self.assertLess(sj["remaining"], prev_remaining)
            prev_remaining = sj["remaining"]

        # After exhausting the limit:
        final_status = self.client.get("/api/chat/guest-status").json()
        self.assertEqual(final_status["used"], limit)
        self.assertEqual(final_status["remaining"], 0)

        # The (limit+1)-th POST must be rejected with 402 and the documented message.
        over = self.client.post("/api/chat/guest", json=self._guest_payload(limit + 1))
        self.assertEqual(over.status_code, 402, msg=over.text)
        body = over.json()
        # FastAPI HTTPException serialises as {"detail": "..."}.
        self.assertIn("detail", body)
        expected_fragment = f"You have used all {limit} free guest messages"
        self.assertIn(expected_fragment, body["detail"])
        self.assertIn("Sign in", body["detail"])

    def test_guest_remaining_in_sse_usage_chunk(self) -> None:
        limit = self.api_module.GUEST_MAX_TURNS
        # First (and so far only) successful guest turn -> used=1.
        resp = self.client.post("/api/chat/guest", json=self._guest_payload(1))
        self.assertEqual(resp.status_code, 200, msg=resp.text)

        chunks = self._sse_chunks(resp.text)
        self.assertTrue(chunks, msg=f"no SSE chunks parsed from body: {resp.text!r}")

        # Find the final chunk carrying a `usage` object (the done frame).
        usage_chunks = [c for c in chunks if isinstance(c.get("usage"), dict)]
        self.assertTrue(usage_chunks, msg=f"no usage chunk in SSE: {chunks!r}")
        final_usage = usage_chunks[-1]["usage"]
        self.assertIn("guest_remaining", final_usage)
        self.assertEqual(final_usage["guest_remaining"], limit - 1)

    def test_guest_cookie_persists_across_calls(self) -> None:
        limit = self.api_module.GUEST_MAX_TURNS
        # First call: no cookie supplied.
        r1 = self.client.post("/api/chat/guest", json=self._guest_payload(1))
        self.assertEqual(r1.status_code, 200)
        cookie_v1 = r1.cookies.get(self.api_module.GUEST_COOKIE_NAME)
        self.assertTrue(cookie_v1, msg=f"first response did not set guest cookie: {dict(r1.cookies)!r}")

        # TestClient persists cookies across requests. Make a second call with
        # the same client and assert the cookie id is unchanged (or the server
        # does not rotate it to a new value on every turn).
        self.assertEqual(
            self.client.cookies.get(self.api_module.GUEST_COOKIE_NAME),
            cookie_v1,
            msg="client cookie jar should keep the server-issued guest id",
        )

        r2 = self.client.post("/api/chat/guest", json=self._guest_payload(2))
        self.assertEqual(r2.status_code, 200)
        # Server may re-send the same cookie value on every response; what
        # matters is that the client's stored cookie id did not change.
        self.assertEqual(
            self.client.cookies.get(self.api_module.GUEST_COOKIE_NAME),
            cookie_v1,
        )

        # A brand-new TestClient (no cookie) from the same IP: engine tracks
        # usage by max(IP-bucket, cookie-bucket), so a fresh cookie still sees
        # the IP-bucket's current count (= 2 after the two calls above). This
        # is a LAX check — if impl changes to cookie-only, used may be 0.
        fresh = self._TestClient(self.api_module.app)
        try:
            s = fresh.get("/api/chat/guest-status").json()
            # Document the actual behavior: engine takes the max, so used>=2.
            self.assertGreaterEqual(
                s["used"], 2,
                msg=(
                    "engine tracks guest usage by max(ip,cookie); a fresh "
                    "cookie from the same IP should inherit the IP tally. "
                    f"got used={s['used']!r} (limit={limit})"
                ),
            )
            self.assertLessEqual(s["used"], limit)
        finally:
            fresh.close()


if __name__ == "__main__":
    unittest.main()
