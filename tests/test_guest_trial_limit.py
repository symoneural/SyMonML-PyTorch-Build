#!/usr/bin/env python3
"""No-anonymous-generation & Commercial Readiness authorization tests.

Replaces the retired 3-message guest trial checks:
  - GET /api/chat/guest-status and POST /api/chat/guest are removed (404).
  - Anonymous POST /v1/chat/completions is rejected with HTTP 401 unconditionally.
  - Anonymous / customer access to GET /api/admin/readiness is rejected (401 / 403),
    while an authenticated owner/admin receives the sanitized Commercial Readiness report.

All CPU-only, zero-GPU, zero-live-service mutation.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
TESTS_DIR = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))


class NoAnonymousGenerationTests(unittest.TestCase):
    api_module = None
    orig_model_hook = None
    orig_auth_hook = None
    orig_billing_hook = None
    orig_env: dict[str, str | None] = {}
    tmp_auth_db: str = ""
    tmp_billing_db: str = ""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_auth_db = tempfile.mktemp(suffix=".sqlite3", prefix="noanon_auth_")
        cls.tmp_billing_db = tempfile.mktemp(suffix=".sqlite3", prefix="noanon_billing_")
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

        from engine.api import app as api_module  # noqa: E402
        from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
        from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
        from _stub_api_runner import StubStreamingModelHook  # noqa: E402
        from fastapi.testclient import TestClient  # noqa: E402

        cls.api_module = api_module
        cls.orig_model_hook = api_module.model_hook
        cls.orig_auth_hook = api_module.auth_hook
        cls.orig_billing_hook = api_module.billing_hook

        cls.auth = AuthAccessHook(Path(cls.tmp_auth_db))
        cls.billing = BillingLedgerHook(Path(cls.tmp_billing_db))
        api_module.model_hook = StubStreamingModelHook()
        api_module.auth_hook = cls.auth
        api_module.billing_hook = cls.billing
        cls._TestClient = TestClient

        cls.auth.create_user("noanon-owner@example.test", role="owner", password="OwnerPass!123")
        cls.auth.create_user("noanon-cust@example.test", role="customer", password="CustPass!123")

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.api_module is not None:
            cls.api_module.model_hook = cls.orig_model_hook
            cls.api_module.auth_hook = cls.orig_auth_hook
            cls.api_module.billing_hook = cls.orig_billing_hook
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

    def test_01_guest_trial_routes_removed_and_anonymous_chat_blocked(self) -> None:
        client = self._TestClient(self.api_module.app)
        try:
            self.assertEqual(client.get("/api/chat/guest-status").status_code, 404)
            r_guest = client.post(
                "/api/chat/guest",
                json={"messages": [{"role": "user", "content": "Hello"}], "stream": True},
            )
            self.assertEqual(r_guest.status_code, 404)

            # Anonymous /v1/chat/completions must be refused (401) for both stream & non-stream
            for stream in (True, False):
                r_chat = client.post(
                    "/v1/chat/completions",
                    json={"messages": [{"role": "user", "content": "Hello"}], "stream": stream},
                )
                self.assertEqual(r_chat.status_code, 401, msg=f"stream={stream}: {r_chat.text}")

            # Invalid Bearer token must also be refused (401)
            r_bad = client.post(
                "/v1/chat/completions",
                headers={"Authorization": "Bearer invalid-token-xyz"},
                json={"messages": [{"role": "user", "content": "Hello"}], "stream": False},
            )
            self.assertEqual(r_bad.status_code, 401)
        finally:
            client.close()

    def test_02_readiness_endpoint_is_admin_gated_and_returns_evidence(self) -> None:
        anon = self._TestClient(self.api_module.app)
        cust = self._TestClient(self.api_module.app)
        owner = self._TestClient(self.api_module.app)
        try:
            self.assertEqual(anon.get("/api/admin/readiness").status_code, 401)

            self.assertEqual(
                cust.post("/api/auth/login", json={"email": "noanon-cust@example.test", "password": "CustPass!123"}).status_code,
                200,
            )
            self.assertEqual(cust.get("/api/admin/readiness").status_code, 403)

            self.assertEqual(
                owner.post("/api/auth/login", json={"email": "noanon-owner@example.test", "password": "OwnerPass!123"}).status_code,
                200,
            )
            # First verify HOLD state cleanly when no commissioning_report.json exists
            with tempfile.TemporaryDirectory(prefix="symon-empty-train-") as empty_train:
                prev_tr = os.environ.get("SYMON_TRAINING_ROOT")
                os.environ["SYMON_TRAINING_ROOT"] = empty_train
                try:
                    res_hold = owner.get("/api/admin/readiness")
                finally:
                    if prev_tr is None:
                        os.environ.pop("SYMON_TRAINING_ROOT", None)
                    else:
                        os.environ["SYMON_TRAINING_ROOT"] = prev_tr
            self.assertEqual(res_hold.status_code, 200, res_hold.text)
            hold_body = res_hold.json()
            self.assertTrue(hold_body["ok"])
            self.assertEqual(hold_body["release_status"], "hold")
            self.assertTrue(any(g["blocking"] for g in hold_body["gates"]))
            self.assertEqual(hold_body["recommended_next_action"]["ready_to_launch_automatically"], False)
            self.assertTrue(all(not t["runnable"] for t in hold_body["planned_tracks"]))

            # Also verify live readiness endpoint cleanly (commissioned when report passes)
            res = owner.get("/api/admin/readiness")
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertTrue(body["ok"])
            self.assertIn(body["release_status"], ("hold", "commissioned"))
            self.assertTrue(all(not t["runnable"] for t in body["planned_tracks"]))
        finally:
            anon.close()
            cust.close()
            owner.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
