#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Comprehensive tests for GitHub OAuth 2.0 sign-in, native iOS exchange, and UDS rate-limit isolation."""
from __future__ import annotations

import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api import dependencies
from engine.api.hooks import github_oauth as gh
from engine.api.hooks.auth_hook import AuthAccessHook
from engine.api.hooks.auth_schema import OAUTH_NONCE_COOKIE_NAME, SESSION_COOKIE_NAME
from engine.api.hooks.billing_hook import BillingLedgerHook
from engine.api.routes import auth_and_access, oauth


def _make_test_app(tmp_dir: Path) -> tuple[FastAPI, SimpleNamespace]:
    auth_hook = AuthAccessHook(db_path=tmp_dir / "auth.sqlite3")
    billing_hook = BillingLedgerHook(db_path=tmp_dir / "billing.sqlite3")

    rt = SimpleNamespace(
        auth_hook=auth_hook,
        billing_hook=billing_hook,
        ADMIN_TOKEN="",
        REQUIRE_AUTH_ENV=False,
        _is_remote_host=dependencies.is_remote_host,
        _client_ip_from_request=dependencies.client_ip_from_request,
        _customer_chat_status_payload=lambda: {"enabled": True},
    )
    rt._extract_session_user = lambda req, symon_session=None: dependencies.extract_session_user(
        rt, req, symon_session
    )
    rt._check_login_rate_limit = lambda ip, email: dependencies.check_login_rate_limit(rt, ip, email)
    rt._record_login_result = lambda ip, email, *, success: dependencies.record_login_result(
        rt, ip, email, success=success
    )
    rt._check_signup_rate_limit = lambda ip: dependencies.check_signup_rate_limit(rt, ip)
    deps = dependencies.make_auth_dependencies(rt)
    rt.require_logged_in_user = deps["require_logged_in_user"]
    rt.require_logged_in_admin = deps["require_logged_in_admin"]
    rt.require_admin_auth = deps["require_admin_auth"]

    app = FastAPI()
    app.include_router(auth_and_access.build_router(rt))
    app.include_router(oauth.build_router(rt))
    return app, rt


class GitHubOAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-gh-oauth-")
        self.tmp_dir = Path(self._tmp.name)
        self._prev_cfg_dir = os.environ.get("SYMON_CONFIG_DIR")
        os.environ["SYMON_CONFIG_DIR"] = str(self.tmp_dir / "config")
        self.app, self.rt = _make_test_app(self.tmp_dir)
        # Simulate reverse proxy (Caddy) forwarding over loopback so X-Forwarded-For is honored.
        self.client = TestClient(self.app, client=("127.0.0.1", 50000))
        self.gh_env = {
            "SYMON_GITHUB_OAUTH_CLIENT_ID": "gh_test_client_id_123",
            "SYMON_GITHUB_OAUTH_CLIENT_SECRET": "gh_test_secret_never_leak_456",
            "SYMON_GITHUB_OWNER_LOGINS": "garrett-owner",
            "SYMON_PUBLIC_BASE_URL": "https://symoneural.com",
        }

    def tearDown(self) -> None:
        if self._prev_cfg_dir is None:
            os.environ.pop("SYMON_CONFIG_DIR", None)
        else:
            os.environ["SYMON_CONFIG_DIR"] = self._prev_cfg_dir
        self._tmp.cleanup()

    def test_01_unconfigured_provider_discovery_and_fail_closed_start(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SYMON_GITHUB_OAUTH_CLIENT_ID", None)
            os.environ.pop("SYMON_GITHUB_OAUTH_CLIENT_SECRET", None)
            res = self.client.get("/api/auth/oauth/providers")
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.json()["providers"]["github"]["enabled"])

            st = self.client.get("/api/auth/status")
            self.assertEqual(st.status_code, 200)
            self.assertFalse(st.json()["oauth_providers"]["github"]["enabled"])

            # JSON callers get 503; browser callers redirect cleanly with oauth_error
            j_start = self.client.get(
                "/api/auth/github/start",
                headers={"Accept": "application/json"},
                follow_redirects=False,
            )
            self.assertEqual(j_start.status_code, 503)

            b_start = self.client.get("/api/auth/github/start?next=/symonchat/", follow_redirects=False)
            self.assertEqual(b_start.status_code, 303)
            self.assertIn("oauth_error=", b_start.headers["location"])

    def test_02_provider_discovery_never_leaks_client_id_or_secret(self) -> None:
        with mock.patch.dict(os.environ, self.gh_env):
            res = self.client.get("/api/auth/oauth/providers")
            self.assertEqual(res.status_code, 200)
            raw = res.text
            self.assertNotIn("gh_test_client_id_123", raw)
            self.assertNotIn("gh_test_secret_never_leak_456", raw)
            gh_info = res.json()["providers"]["github"]
            self.assertTrue(gh_info["enabled"])
            self.assertEqual(gh_info["start_url"], "/api/auth/github/start")
            self.assertEqual(gh_info["callback_path"], "/api/auth/github/callback")

    def test_03_owner_login_via_github_clears_lockout_and_sets_secure_cookie(self) -> None:
        # Simulate 10 failed password attempts locking out gmcdonald@symoneural.com on a real client IP
        for _ in range(10):
            self.rt._record_login_result("203.0.113.42", "gmcdonald@symoneural.com", success=False)
        locked = self.client.post(
            "/api/auth/login",
            json={"email": "gmcdonald@symoneural.com", "password": "wrong-password"},
            headers={"X-Forwarded-For": "203.0.113.42"},
        )
        self.assertEqual(locked.status_code, 429)
        self.assertIn("Passkey", locked.json()["detail"])

        with mock.patch.dict(os.environ, self.gh_env):
            start = self.client.get(
                "/api/auth/github/start?next=/administration/",
                headers={"X-Forwarded-Proto": "https", "Host": "symoneural.com", "X-Forwarded-For": "203.0.113.42"},
                follow_redirects=False,
            )
            self.assertEqual(start.status_code, 302)
            loc = urllib.parse.urlsplit(start.headers["location"])
            self.assertEqual(loc.netloc, "github.com")
            q = urllib.parse.parse_qs(loc.query)
            self.assertEqual(q["redirect_uri"][0], "https://symoneural.com/api/auth/github/callback")
            self.assertEqual(q["scope"][0], "read:user user:email")
            state = q["state"][0]
            nonce = start.cookies.get(OAUTH_NONCE_COOKIE_NAME)
            self.assertTrue(nonce)

            with mock.patch.object(gh, "exchange_github_code", return_value="gho_ephemeral_token"), mock.patch.object(
                gh,
                "fetch_github_identity",
                return_value={
                    "provider_user_id": "99001122",
                    "login": "garrett-owner",
                    "name": "Garrett",
                    "verified_emails": ["gpmcdonald87@gmail.com"],
                },
            ):
                self.client.cookies.set(OAUTH_NONCE_COOKIE_NAME, nonce)
                cb = self.client.get(
                    f"/api/auth/github/callback?code=gh_code_xyz&state={state}",
                    headers={
                        "X-Forwarded-Proto": "https",
                        "Host": "symoneural.com",
                        "X-Forwarded-For": "203.0.113.42",
                    },
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 303)
            self.assertEqual(cb.headers["location"], "/administration/")
            set_cookies = cb.headers.get_list("set-cookie")
            sess_cookie = [c for c in set_cookies if c.startswith(f"{SESSION_COOKIE_NAME}=")][0]
            self.assertIn("HttpOnly", sess_cookie)
            self.assertIn("Secure", sess_cookie)
            self.assertIn("SameSite=lax", sess_cookie)

            # Verify session belongs to the primary owner account (gmcdonald@symoneural.com)
            sess_val = cb.cookies.get(SESSION_COOKIE_NAME)
            self.assertTrue(sess_val)
            me = self.client.get(
                "/api/auth/me",
                headers={"Cookie": f"{SESSION_COOKIE_NAME}={sess_val}"},
            ).json()
            self.assertTrue(me["authenticated"])
            self.assertEqual(me["user"]["email"], "gmcdonald@symoneural.com")
            self.assertEqual(me["user"]["role"], "owner")
            self.assertIn("github", me["user"]["oauth_providers"])

            # Verify prior lockout on 203.0.113.42 for gmcdonald@symoneural.com was cleared
            self.rt._check_login_rate_limit("203.0.113.42", "gmcdonald@symoneural.com")

            # Verify replaying the same OAuth state fails closed
            self.client.cookies.set(OAUTH_NONCE_COOKIE_NAME, nonce)
            replay = self.client.get(
                f"/api/auth/github/callback?code=gh_code_xyz&state={state}",
                follow_redirects=False,
            )
            self.assertEqual(replay.status_code, 303)
            self.assertIn("oauth_error=", replay.headers["location"])

    def test_04_new_customer_auto_provision_wallet_and_unlink_guard(self) -> None:
        with mock.patch.dict(os.environ, self.gh_env):
            start = self.client.get("/api/auth/github/start?next=//evil.example/steal", follow_redirects=False)
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["location"]).query)["state"][0]
            nonce = start.cookies.get(OAUTH_NONCE_COOKIE_NAME)

            with mock.patch.object(gh, "exchange_github_code", return_value="gho_cust"), mock.patch.object(
                gh,
                "fetch_github_identity",
                return_value={
                    "provider_user_id": "55443322",
                    "login": "new-customer",
                    "name": "New Customer",
                    "verified_emails": ["newcust@example.com"],
                },
            ):
                self.client.cookies.set(OAUTH_NONCE_COOKIE_NAME, nonce)
                cb = self.client.get(
                    f"/api/auth/github/callback?code=gh_code_cust&state={state}",
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 303)
            # Open redirect was sanitized cleanly back to /symonchat/
            self.assertEqual(cb.headers["location"], "/symonchat/")

            me = self.client.get("/api/auth/me").json()["user"]
            self.assertEqual(me["email"], "newcust@example.com")
            self.assertEqual(me["role"], "customer")
            self.assertFalse(me["has_password"])
            self.assertEqual(me["oauth_providers"], ["github"])

            # Wallet initialized cleanly at 0 tokens
            wallet = self.rt.billing_hook.get_wallet(me["id"], me["email"])
            self.assertEqual(int(wallet["balance_tokens"]), 0)

            # Identities endpoint lists github
            idents = self.client.get("/api/auth/oauth/identities").json()
            self.assertEqual(len(idents["identities"]), 1)
            self.assertEqual(idents["identities"][0]["provider_login"], "new-customer")

            # Unlinking only sign-in method when password is unset must be refused (prevents self-lockout)
            refuse = self.client.delete("/api/auth/oauth/identities/github")
            self.assertEqual(refuse.status_code, 400)
            self.assertIn("optional password", refuse.json()["detail"].lower())

    def test_05_native_apple_exchange_code_single_use_and_redirect_allowlist(self) -> None:
        with mock.patch.dict(os.environ, self.gh_env):
            # Disallowed mobile redirect rejected (400)
            bad = self.client.get(
                "/api/auth/github/start?mobile_redirect=https://evil.example/cb",
                follow_redirects=False,
            )
            self.assertEqual(bad.status_code, 400)

            # Allowed SymonControl iOS callback
            start = self.client.get(
                "/api/auth/github/start?mobile_redirect=symoncontrol://oauth/callback",
                follow_redirects=False,
            )
            self.assertEqual(start.status_code, 302)
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["location"]).query)["state"][0]
            nonce = start.cookies.get(OAUTH_NONCE_COOKIE_NAME)

            with mock.patch.object(gh, "exchange_github_code", return_value="gho_ios"), mock.patch.object(
                gh,
                "fetch_github_identity",
                return_value={
                    "provider_user_id": "99001122",
                    "login": "garrett-owner",
                    "name": "Garrett",
                    "verified_emails": ["gmcdonald@symoneural.com"],
                },
            ):
                self.client.cookies.set(OAUTH_NONCE_COOKIE_NAME, nonce)
                cb = self.client.get(
                    f"/api/auth/github/callback?code=gh_code_ios&state={state}",
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 302)
            self.assertTrue(cb.headers["location"].startswith("symoncontrol://oauth/callback?code="))
            ex_code = urllib.parse.parse_qs(urllib.parse.urlsplit(cb.headers["location"]).query)["code"][0]

            # Exchange code once -> succeeds & sets symon_session cookie
            fresh = TestClient(self.app)
            ex = fresh.post("/api/auth/oauth/exchange", json={"code": ex_code})
            self.assertEqual(ex.status_code, 200)
            self.assertEqual(ex.json()["user"]["email"], "gmcdonald@symoneural.com")
            self.assertEqual(ex.json()["user"]["role"], "owner")

            # Replaying the same exchange code fails (401)
            replay = fresh.post("/api/auth/oauth/exchange", json={"code": ex_code})
            self.assertEqual(replay.status_code, 401)

    def test_06_csrf_missing_nonce_and_unverified_emails_blocked(self) -> None:
        with mock.patch.dict(os.environ, self.gh_env):
            start = self.client.get("/api/auth/github/start", follow_redirects=False)
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["location"]).query)["state"][0]
            # Call callback from a different client without the nonce cookie -> rejected
            attacker = TestClient(self.app)
            cb = attacker.get(f"/api/auth/github/callback?code=abc&state={state}", follow_redirects=False)
            self.assertEqual(cb.status_code, 303)
            self.assertIn("oauth_error=", cb.headers["location"])

            # Verified email check inside fetch_github_identity ignores unverified emails
            with mock.patch.object(
                gh,
                "_github_api_get",
                side_effect=[
                    {"id": 777, "login": "spoof", "name": "Spoof"},
                    [
                        {"email": "gmcdonald@symoneural.com", "verified": False, "primary": True},
                        {"email": "real@example.com", "verified": True, "primary": False},
                    ],
                ],
            ):
                ident = gh.fetch_github_identity("tok")
            self.assertEqual(ident["verified_emails"], ["real@example.com"])

    def test_07_uds_client_ip_resolution_uses_forwarded_for(self) -> None:
        fake_req = SimpleNamespace(client=None, headers={"x-forwarded-for": "198.51.100.24, 127.0.0.1"})
        self.assertEqual(dependencies.client_ip_from_request(fake_req), "198.51.100.24")
        empty_client = SimpleNamespace(client=SimpleNamespace(host=""), headers={"x-forwarded-for": "198.51.100.99"})
        self.assertEqual(dependencies.client_ip_from_request(empty_client), "198.51.100.99")


if __name__ == "__main__":
    unittest.main()
