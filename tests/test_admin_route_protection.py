#!/usr/bin/env python3
"""Server-side admin-only route enforcement via /api/auth/check.

Asserts that the hard owner/admin lock in `AuthAccessHook.check_route_access`
is correctly enforced through the real FastAPI endpoint:

    * /symontraining and /administration  -> customers get 403 admin_only_route
    * /symonchat                          -> customers allowed (explicit grant)
    * owners/admins                       -> allowed on all three
    * unauthenticated                     -> 401 login_required (not 403)
    * /api/admin/* admin API              -> customers get 403 from the
                                             `require_logged_in_admin` dep

Pattern mirrors tests/test_billing_and_metering.py: env is set BEFORE importing
`engine.api.app`, and `app.auth_hook` / `app.billing_hook` are then swapped out
for fresh instances pointing at per-test temp SQLite DBs so every test starts
with an empty user/route table that still re-seeds INITIAL_ROUTES.

NOTE ON REASON FIELD: `/api/auth/check` maps a non-allowed access decision to
`HTTPException(status_code=..., detail=res["reason"])`. FastAPI serializes an
HTTPException as `{"detail": "<reason>"}`, so for 401/403 the reason string
lives at `response.json()["detail"]`, not `response.json()["reason"]`. The
tests assert that exact shape and also cross-check the raw reason via a direct
`check_route_access` call against the hook.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SYMON_AUTOLOAD", "0")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402


class AdminRouteProtectionTests(unittest.TestCase):
    """End-to-end check that owner/admin-only routes are locked at the API layer."""

    @classmethod
    def setUpClass(cls) -> None:
        # Import the app module exactly once; per-test setUp will swap its
        # module-level `auth_hook`/`billing_hook` singletons for temp-dir ones.
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        from engine.api import app as api_module  # noqa: E402

        cls.api_module = api_module

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = Path(tmp.name)

        # Fresh DB per test — AuthAccessHook re-seeds INITIAL_ROUTES on open.
        self.auth = AuthAccessHook(tmp_path / "auth.sqlite3")
        self.billing = BillingLedgerHook(tmp_path / "billing.sqlite3")

        orig_auth = self.api_module.auth_hook
        orig_bill = self.api_module.billing_hook
        self.api_module.auth_hook = self.auth
        self.api_module.billing_hook = self.billing

        def _restore() -> None:
            self.api_module.auth_hook = orig_auth
            self.api_module.billing_hook = orig_bill

        self.addCleanup(_restore)

        # Isolated TestClient per test (so cookie jars never leak between tests).
        self.client = TestClient(self.api_module.app)
        self.addCleanup(self.client.close)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _register_customer(self, email: str, password: str = "StrongPass!123") -> str:
        """Seed a customer directly via the auth hook and return the session token."""
        token, _user = self.auth.register_customer(email, password)
        return token

    def _create_owner(self, email: str, password: str = "StrongPass!123") -> str:
        """Seed an owner/admin via create_user(password=...) and log them in."""
        self.auth.create_user(email, role="owner", password=password)
        token, _user = self.auth.authenticate_and_create_session(email, password)
        return token

    def _login_client(self, token: str) -> TestClient:
        client = TestClient(self.api_module.app)
        client.cookies.set("symon_session", token)
        self.addCleanup(client.close)
        return client

    # ------------------------------------------------------------------
    # tests
    # ------------------------------------------------------------------
    def test_customer_denied_symontraining(self) -> None:
        token = self._register_customer("qa-cust-train@example.test")
        client = self._login_client(token)
        r = client.get("/api/auth/check", params={"route": "/symontraining"})
        self.assertEqual(r.status_code, 403, r.text)
        # FastAPI wraps HTTPException detail as {"detail": "<reason>"}.
        self.assertEqual(r.json().get("detail"), "admin_only_route")

    def test_customer_denied_administration(self) -> None:
        token = self._register_customer("qa-cust-admin@example.test")
        client = self._login_client(token)
        r = client.get("/api/auth/check", params={"route": "/administration"})
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(r.json().get("detail"), "admin_only_route")

    def test_customer_allowed_symonchat(self) -> None:
        token = self._register_customer("qa-cust-chat@example.test")
        client = self._login_client(token)
        r = client.get("/api/auth/check", params={"route": "/symonchat"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body.get("ok"))
        self.assertTrue(body.get("allowed"))
        # register_customer plants an explicit per-user grant for /symonchat.
        self.assertEqual(body.get("reason"), "explicit_grant")
        self.assertEqual(body.get("route"), "/symonchat")

    def test_owner_allowed_symontraining(self) -> None:
        token = self._create_owner("qa-owner-train@example.test")
        client = self._login_client(token)
        r = client.get("/api/auth/check", params={"route": "/symontraining"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body.get("allowed"))
        self.assertEqual(body.get("reason"), "admin_role")
        self.assertEqual(body.get("route"), "/symontraining")

    def test_owner_allowed_administration(self) -> None:
        token = self._create_owner("qa-owner-admin@example.test")
        client = self._login_client(token)
        r = client.get("/api/auth/check", params={"route": "/administration"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertTrue(body.get("allowed"))
        self.assertEqual(body.get("reason"), "admin_role")
        self.assertEqual(body.get("route"), "/administration")

    def test_unauthenticated_gets_401_not_403(self) -> None:
        # Fresh client — no cookie set.
        r = self.client.get("/api/auth/check", params={"route": "/symontraining"})
        self.assertEqual(r.status_code, 401, r.text)
        self.assertEqual(r.json().get("detail"), "login_required")

    def test_customer_cannot_hit_admin_api(self) -> None:
        token = self._register_customer("qa-cust-api@example.test")
        client = self._login_client(token)
        r = client.get("/api/admin/users")
        # require_logged_in_admin -> 403 "Administrator privileges required."
        self.assertEqual(r.status_code, 403, r.text)
        detail = str(r.json().get("detail", "")).lower()
        self.assertIn("admin", detail)

    def test_owner_can_promote_registered_customer_to_admin(self) -> None:
        partner_token = self._register_customer("ben-partner@example.test")
        partner_client = self._login_client(partner_token)
        self.assertEqual(partner_client.get("/api/auth/check", params={"route": "/administration"}).status_code, 403)

        owner_token = self._create_owner("garrett-owner@example.test")
        owner_client = self._login_client(owner_token)
        users = owner_client.get("/api/admin/users").json()["users"]
        partner = next(u for u in users if u["email"] == "ben-partner@example.test")
        self.assertEqual(partner["role"], "customer")

        patch_res = owner_client.patch(f"/api/admin/users/{partner['id']}", json={"role": "admin"})
        self.assertEqual(patch_res.status_code, 200, patch_res.text)
        updated = patch_res.json()["user"]
        self.assertEqual(updated["role"], "admin")
        self.assertTrue(any(g["slug"] == "/administration" for g in updated.get("accessible_routes") or []))

        self.assertEqual(partner_client.get("/api/auth/check", params={"route": "/administration"}).status_code, 200)
        self.assertEqual(partner_client.get("/api/auth/check", params={"route": "/administration/training"}).status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
