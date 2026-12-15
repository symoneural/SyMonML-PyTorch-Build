"""In-process session/route integration tests. No GPU, worker, live DB or remote host."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import dependencies
from engine.api.hooks.auth_hook import SYSTEM_ACTOR, AuthAccessHook, INITIAL_USERS, SESSION_COOKIE_NAME
from engine.api.routes import app_gateway, app_portal, auth_and_access

CATALOG = "/api/apps/catalog"
REMOTE = {"id": "reports", "name": "Reports", "description": "Monthly summary",
          "upstream": "https://10.2.3.4:8080"}


class PortalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth = AuthAccessHook(Path(tmp.name) / "auth.sqlite")
        rt = SimpleNamespace(auth_hook=self.auth, ADMIN_TOKEN="test-only", REQUIRE_AUTH_ENV=False)
        rt._extract_session_user = partial(dependencies.extract_session_user, rt)
        vars(rt).update(dependencies.make_auth_dependencies(rt))
        app = FastAPI()
        dependencies.register_security_middleware(app, rt, [])
        app.include_router(auth_and_access.build_router(rt))
        app.include_router(app_portal.build_router(rt))
        app.include_router(app_gateway.build_router(rt))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.remote = self.auth.create_route(slug="/apps/reports", name="Reports")
        self.calc = self.auth.create_route(slug="/ravencalc", name="RavenCalc",
                                           target_url="https://private.example.test")
        self.token, self.user = self.auth.register_customer("customer@example.test", "fixture-pass")
        self.client.cookies.set(SESSION_COOKIE_NAME, self.token)
        self.pool = Path(tmp.name) / "pool.json"
        self.pool.write_text(json.dumps([REMOTE]), encoding="utf-8")
        env = patch.dict(os.environ, SYMON_BROWSER_POOL=str(self.pool))
        env.start()
        self.addCleanup(env.stop)

    def grant(self, route, allowed=True):
        self.auth.set_user_route_access(self.user["id"], route["id"], allowed)

    def launch(self, app_id, **kwargs):
        return self.client.post(f"/api/apps/{app_id}/launch", **kwargs)

    def ids(self):
        response = self.client.get(CATALOG)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        return [app["id"] for app in response.json()["apps"]]

    def test_requires_real_cookie_even_in_local_mode(self):
        self.client.cookies.clear()
        self.assertEqual(self.client.get(CATALOG).status_code, 401)
        self.assertEqual(self.launch("symonchat", headers={"Authorization": "Bearer test-only"}).status_code, 401)

    def test_only_assigned_apps_and_public_fields(self):
        self.assertEqual(self.ids(), ["symonchat"])
        self.grant(self.calc)
        self.grant(self.remote)
        self.assertEqual(self.ids(), ["symonchat", "ravencalc", "reports"])
        data = self.client.get(CATALOG).json()
        self.assertEqual(data["schema"], "symon.apps.v1")
        self.assertEqual(data["account"], {"email": self.user["email"]})
        for app in data["apps"]:
            self.assertEqual(
                set(app),
                {"id", "name", "title", "description", "kind", "path", "capabilities", "readiness", "access_policy"},
            )
            self.assertEqual(app["access_policy"], "per_account_grant")
            self.assertIn(app["readiness"], ("ready", "unavailable"))
            self.assertIsInstance(app["capabilities"], list)
            self.assertTrue(len(app["capabilities"]) >= 1)
        self.assertNotIn("private.example.test", str(data))
        self.assertNotIn(REMOTE["upstream"], str(data))
        self.assertNotIn("target_url", self.client.get("/api/auth/me").text)
        self.assertEqual(self.launch("ravencalc").json(), {"url": "/calculate/"})
        self.assertEqual(self.launch("symonchat").json(), {"url": "/symonchat/"})
        other, _ = self.auth.register_customer("other@example.test", "fixture-pass")
        self.client.cookies.set(SESSION_COOKIE_NAME, other)
        self.assertEqual(self.ids(), ["symonchat"])
        self.assertEqual(self.launch("ravencalc").status_code, 404)
        self.assertEqual(self.launch("reports").status_code, 404)

    def test_recheck_each_launch_without_inherited_or_public_grants(self):
        self.grant(self.auth.create_route(slug="/apps", name="Parent"))
        self.auth.update_route(self.calc["id"], is_public=True)
        self.assertEqual(self.ids(), ["symonchat"])
        self.assertEqual(self.launch("ravencalc").status_code, 404)
        self.assertEqual(self.launch("reports").json(), self.launch("unknown").json())
        self.grant(self.remote)
        self.assertEqual(self.ids(), ["symonchat", "reports"])
        res = self.launch("reports")
        self.assertEqual(res.json(), {"url": "/run/reports/"})
        self.assertIn("no-store", res.headers["cache-control"])
        self.grant(self.remote, False)
        self.assertEqual(self.launch("reports").status_code, 404)
        self.assertEqual(self.ids(), ["symonchat"])

    def test_gateway_checks_new_grants_and_configuration_on_every_request(self):
        route = "/api/apps/reports/authorize"
        self.assertEqual(self.client.get(route).status_code, 404)
        self.grant(self.remote)
        res = self.client.get(route)
        self.assertEqual(res.status_code, 204)
        self.assertEqual(res.headers["x-symon-account"], str(self.user["id"]))
        self.assertIn("no-store", res.headers["cache-control"])
        self.assertEqual(self.client.get("/api/apps/symonchat/authorize").status_code, 404)
        self.grant(self.remote, False)
        self.assertEqual(self.client.get(route).status_code, 404)
        self.grant(self.remote)
        self.pool.write_text("[]", encoding="utf-8")
        self.assertEqual(self.client.get(route).status_code, 404)
        self.assertEqual(self.launch("reports").status_code, 404)

    def test_gateway_does_not_reuse_an_old_session(self):
        self.grant(self.remote)
        path = "/api/apps/reports/authorize"
        self.assertEqual(self.client.get(path).status_code, 204)
        self.auth.revoke_session_token(self.token)
        self.assertEqual(self.client.get(path).status_code, 401)
        fresh, _ = self.auth.authenticate_and_create_session(self.user["email"], "fixture-pass")
        self.client.cookies.set(SESSION_COOKIE_NAME, fresh)
        self.assertEqual(self.client.get(path).status_code, 204)
        self.auth.update_user(self.user["id"], actor=SYSTEM_ACTOR, active=False)
        self.assertEqual(self.client.get(path).status_code, 401)

    def test_revoke_and_disable(self):
        self.auth.revoke_session_token(self.token)
        self.assertEqual(self.client.get(CATALOG).status_code, 401)
        self.assertEqual(self.launch("symonchat").status_code, 401)
        fresh, _ = self.auth.authenticate_and_create_session(self.user["email"], "fixture-pass")
        self.client.cookies.set(SESSION_COOKIE_NAME, fresh)
        self.auth.update_user(self.user["id"], actor=SYSTEM_ACTOR, active=False)
        self.assertEqual(self.client.get(CATALOG).status_code, 401)

    def test_cross_origin_and_credential_mixing_rejected(self):
        for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Origin": "https://elsewhere.example.test"},
                        {"Authorization": "Bearer test-only"}, {"Sec-Fetch-Site": "same-site"}):
            self.assertEqual(self.launch("symonchat", headers=headers).status_code, 403)

    def test_reserved_route_policy(self):
        with self.assertRaises(ValueError):
            self.auth.create_route(slug="/apps/foo", name="Foo", is_public=True)
        for change in ({"is_public": True}, {"target_url": "https://private.example.test"}):
            with self.assertRaises(ValueError):
                self.auth.update_route(self.remote["id"], **change)
        for slug in ("/apps/reports/files", "/apps/ravencalc", "/apps/symonchat", "/apps/3test"):
            with self.assertRaises(ValueError):
                self.auth.create_route(slug=slug, name="Invalid")

    def test_no_implicit_remote_grants_from_role_or_seed(self):
        seeded = AuthAccessHook(self.auth.db_path)
        owner = next(u for u in seeded.list_users() if u["email"] == INITIAL_USERS[0][0])
        admin = seeded.create_user("admin@example.test", role="admin")
        promoted = seeded.update_user(self.user["id"], actor=SYSTEM_ACTOR, role="admin")
        for user in [owner, admin, promoted]:
            self.assertNotIn(self.remote["id"], user["route_ids"])
            self.assertNotIn(self.remote["slug"], [r["slug"] for r in user["accessible_routes"]])
        self.assertEqual(self.launch("reports").status_code, 404)
        self.grant(self.remote)
        self.assertIn("reports", self.ids())
        self.grant(self.remote, False)
        self.assertEqual(self.launch("reports").status_code, 404)
        with self.assertRaises(ValueError):
            self.grant(self.calc, False)

    def test_session_with_no_grants_sees_empty_catalog(self):
        chat = next(r for r in self.auth.list_routes() if r["slug"] == "/symonchat")
        self.grant(chat, False)
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.launch("symonchat").status_code, 404)

    def test_staged_local_grant_enforcement_for_ravencalc_api(self):
        from engine.api.hooks.billing_hook import BillingLedgerHook
        from engine.api.routes.apps import build_router as build_apps_router

        with tempfile.TemporaryDirectory() as td:
            billing = BillingLedgerHook(Path(td) / "billing.sqlite")
            billing.credit_tokens(user_id=self.user["id"], email=self.user["email"], tokens=50, kind="manual_credit", note="test")
            rt = SimpleNamespace(
                auth_hook=self.auth,
                billing_hook=billing,
                ADMIN_TOKEN="test-only",
                REQUIRE_AUTH_ENV=True,
                _customer_chat_enabled=lambda: True,
                apps_status=lambda: {},
            )
            rt._extract_session_user = partial(dependencies.extract_session_user, rt)
            vars(rt).update(dependencies.make_auth_dependencies(rt))
            rc_app = FastAPI()
            rc_app.include_router(build_apps_router(rt))
            client = TestClient(rc_app)
            self.addCleanup(client.close)
            client.cookies.set(SESSION_COOKIE_NAME, self.token)
            body = {"operation": "differentiate", "expression": "x**3", "variable": "x"}

            # Default OFF preserves existing contract (succeeds without explicit /ravencalc grant)
            with patch.dict(os.environ, SYMON_PORTAL_ENFORCE_LOCAL_GRANTS="0"):
                r_compat = client.post("/api/ravencalc/compute", json=body)
                self.assertEqual(r_compat.status_code, 200, r_compat.text)
                self.assertEqual(billing.get_wallet(self.user["id"])["balance_tokens"], 49)

            # Opt-in ON enforces explicit per-account grant and charges 0 tokens when denied
            with patch.dict(os.environ, SYMON_PORTAL_ENFORCE_LOCAL_GRANTS="1"):
                r_denied = client.post("/api/ravencalc/compute", json=body)
                self.assertEqual(r_denied.status_code, 403)
                self.assertEqual(billing.get_wallet(self.user["id"])["balance_tokens"], 49)

                self.grant(self.calc, True)
                r_ok = client.post("/api/ravencalc/compute", json=body)
                self.assertEqual(r_ok.status_code, 200)
                self.assertEqual(billing.get_wallet(self.user["id"])["balance_tokens"], 48)

                # Immediate revocation re-check
                self.grant(self.calc, False)
                r_revoked = client.post("/api/ravencalc/compute", json=body)
                self.assertEqual(r_revoked.status_code, 403)
                self.assertEqual(billing.get_wallet(self.user["id"])["balance_tokens"], 48)

    def test_concurrent_admin_grant_revoke_and_catalog_reads(self) -> None:
        """Concurrent per-account admin grant/revoke mutations + catalog reads complete with 0 lock errors."""
        import concurrent.futures

        self.auth.create_user("concurrent-b@example.test", role="customer", password="fixture-concurrent-pass")
        tok_other, _ = self.auth.authenticate_and_create_session("concurrent-b@example.test", "fixture-concurrent-pass")
        app = self.client.app
        errors: list[str] = []

        def _worker(i: int) -> None:
            try:
                if i % 3 == 0:
                    self.auth.set_user_route_access(self.user["id"], self.calc["id"], bool((i // 3) % 2 == 0))
                elif i % 3 == 1:
                    with TestClient(app) as c_a:
                        c_a.cookies.set(SESSION_COOKIE_NAME, self.token)
                        r = c_a.get(CATALOG)
                        if r.status_code != 200:
                            errors.append(f"user_a_catalog={r.status_code}")
                else:
                    with TestClient(app) as c_b:
                        c_b.cookies.set(SESSION_COOKIE_NAME, tok_other)
                        r_b = c_b.get(CATALOG)
                        if r_b.status_code != 200 or [a["id"] for a in r_b.json()["apps"]] != []:
                            errors.append(f"user_b_leak={r_b.status_code}:{r_b.text}")
            except Exception as exc:
                errors.append(f"exc:{exc!r}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(_worker, range(48)))
        self.assertEqual(errors, [], f"Concurrent grant/revoke errors: {errors}")

        # Final deterministic state after concurrent burst: explicit revoke leaves user_a denied (404) & user_b still empty
        self.auth.set_user_route_access(self.user["id"], self.calc["id"], False)
        self.assertEqual(self.launch("ravencalc").status_code, 404)
        with TestClient(app) as c_b:
            c_b.cookies.set(SESSION_COOKIE_NAME, tok_other)
            self.assertEqual(c_b.get(CATALOG).json()["apps"], [])
