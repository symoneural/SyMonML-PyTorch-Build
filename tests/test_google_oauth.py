#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Comprehensive tests for Google OAuth 2.0 / OIDC (PKCE S256), owner hot-reload config, and native exchange."""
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
from engine.api.hooks import google_oauth as gauth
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


class GoogleOAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-google-oauth-")
        self.tmp_dir = Path(self._tmp.name)
        self._prev_cfg_dir = os.environ.get("SYMON_CONFIG_DIR")
        os.environ["SYMON_CONFIG_DIR"] = str(self.tmp_dir / "config")
        self.app, self.rt = _make_test_app(self.tmp_dir)
        self.client = TestClient(self.app, client=("127.0.0.1", 50002))
        self.google_env = {
            "SYMON_GOOGLE_OAUTH_CLIENT_ID": "1234567890-test.apps.googleusercontent.com",
            "SYMON_GOOGLE_OAUTH_CLIENT_SECRET": "GOCSPX-test-secret-never-leak",
            "SYMON_GOOGLE_OWNER_EMAILS": "garrettmcdonald87@gmail.com",
            "SYMON_PUBLIC_BASE_URL": "https://symoneural.com",
        }

    def tearDown(self) -> None:
        if self._prev_cfg_dir is None:
            os.environ.pop("SYMON_CONFIG_DIR", None)
        else:
            os.environ["SYMON_CONFIG_DIR"] = self._prev_cfg_dir
        self._tmp.cleanup()

    def test_01_unconfigured_fail_closed_and_provider_discovery_no_secret_leak(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SYMON_GOOGLE_OAUTH_CLIENT_ID", None)
            os.environ.pop("SYMON_GOOGLE_OAUTH_CLIENT_SECRET", None)
            res = self.client.get("/api/auth/oauth/providers")
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.json()["providers"]["google"]["enabled"])
            j_start = self.client.get(
                "/api/auth/google/start",
                headers={"Accept": "application/json"},
                follow_redirects=False,
            )
            self.assertEqual(j_start.status_code, 503)

        with mock.patch.dict(os.environ, self.google_env):
            res = self.client.get("/api/auth/oauth/providers")
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("GOCSPX-test-secret-never-leak", res.text)
            self.assertNotIn("1234567890-test.apps.googleusercontent.com", res.text)
            ginfo = res.json()["providers"]["google"]
            self.assertTrue(ginfo["enabled"])
            self.assertEqual(ginfo["start_url"], "/api/auth/google/start")
            self.assertEqual(ginfo["callback_path"], "/api/auth/google/callback")

    def test_02_pkce_s256_owner_login_clears_lockout_and_binds_immutable_sub(self) -> None:
        for _ in range(10):
            self.rt._record_login_result("203.0.113.77", "gmcdonald@symoneural.com", success=False)
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "gmcdonald@symoneural.com", "password": "wrong"},
                headers={"X-Forwarded-For": "203.0.113.77"},
            ).status_code,
            429,
        )

        captured_verifier: list[str] = []

        def _fake_exchange(**kwargs):
            captured_verifier.append(kwargs.get("code_verifier", ""))
            return "ya29.ephemeral_google_access_token"

        with mock.patch.dict(os.environ, self.google_env):
            start = self.client.get(
                "/api/auth/google/start?next=/administration/",
                headers={"X-Forwarded-Proto": "https", "Host": "symoneural.com", "X-Forwarded-For": "203.0.113.77"},
                follow_redirects=False,
            )
            self.assertEqual(start.status_code, 302)
            loc = urllib.parse.urlsplit(start.headers["location"])
            self.assertEqual(loc.netloc, "accounts.google.com")
            q = urllib.parse.parse_qs(loc.query)
            self.assertEqual(q["redirect_uri"][0], "https://symoneural.com/api/auth/google/callback")
            self.assertEqual(q["scope"][0], "openid email profile")
            self.assertEqual(q["code_challenge_method"][0], "S256")
            self.assertTrue(len(q["code_challenge"][0]) >= 43)
            state = q["state"][0]
            nonce = start.cookies.get(OAUTH_NONCE_COOKIE_NAME)
            self.assertTrue(nonce)

            with mock.patch.object(gauth, "exchange_google_code", side_effect=_fake_exchange), mock.patch.object(
                gauth,
                "fetch_google_identity",
                return_value={
                    "provider_user_id": "109876543210987654321",
                    "login": "garrettmcdonald87@gmail.com",
                    "name": "Garrett",
                    "verified_emails": ["garrettmcdonald87@gmail.com"],
                },
            ):
                cb = self.client.get(
                    f"/api/auth/google/callback?code=4/google_auth_code&state={state}",
                    headers={
                        "Cookie": f"{OAUTH_NONCE_COOKIE_NAME}={nonce}",
                        "X-Forwarded-Proto": "https",
                        "Host": "symoneural.com",
                        "X-Forwarded-For": "203.0.113.77",
                    },
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 303)
            self.assertEqual(cb.headers["location"], "/administration/")
            self.assertEqual(len(captured_verifier), 1)
            self.assertTrue(len(captured_verifier[0]) >= 43)

            sess_val = cb.cookies.get(SESSION_COOKIE_NAME)
            self.assertTrue(sess_val)
            me = self.client.get("/api/auth/me", headers={"Cookie": f"{SESSION_COOKIE_NAME}={sess_val}"}).json()
            self.assertTrue(me["authenticated"])
            self.assertEqual(me["user"]["email"], "gmcdonald@symoneural.com")
            self.assertEqual(me["user"]["role"], "owner")
            self.assertIn("google", me["user"]["oauth_providers"])

            # Prior lockout cleared
            self.rt._check_login_rate_limit("203.0.113.77", "gmcdonald@symoneural.com")

    def test_03_new_customer_auto_provision_native_exchange_and_unverified_email_blocked(self) -> None:
        with mock.patch.dict(os.environ, self.google_env):
            # Unverified email must fail closed
            st0 = self.client.get("/api/auth/google/start", follow_redirects=False)
            state0 = urllib.parse.parse_qs(urllib.parse.urlsplit(st0.headers["location"]).query)["state"][0]
            nonce0 = st0.cookies.get(OAUTH_NONCE_COOKIE_NAME)
            with mock.patch.object(gauth, "exchange_google_code", return_value="tok"), mock.patch.object(
                gauth,
                "fetch_google_identity",
                return_value={"provider_user_id": "sub_unv", "login": "u", "name": "U", "verified_emails": []},
            ):
                bad_cb = self.client.get(
                    f"/api/auth/google/callback?code=c0&state={state0}",
                    headers={"Cookie": f"{OAUTH_NONCE_COOKIE_NAME}={nonce0}"},
                    follow_redirects=False,
                )
            self.assertEqual(bad_cb.status_code, 303)
            self.assertIn("oauth_error=", bad_cb.headers["location"])

            # Native iOS flow via mobile_redirect -> single-use code -> /api/auth/oauth/exchange
            st1 = self.client.get(
                "/api/auth/google/start?mobile_redirect=symoncontrol://oauth/callback",
                follow_redirects=False,
            )
            state1 = urllib.parse.parse_qs(urllib.parse.urlsplit(st1.headers["location"]).query)["state"][0]
            nonce1 = st1.cookies.get(OAUTH_NONCE_COOKIE_NAME)
            with mock.patch.object(gauth, "exchange_google_code", return_value="tok1"), mock.patch.object(
                gauth,
                "fetch_google_identity",
                return_value={
                    "provider_user_id": "sub_ios_cust_42",
                    "login": "newgoogle@example.com",
                    "name": "New Google User",
                    "verified_emails": ["newgoogle@example.com"],
                },
            ):
                ios_cb = self.client.get(
                    f"/api/auth/google/callback?code=c1&state={state1}",
                    headers={"Cookie": f"{OAUTH_NONCE_COOKIE_NAME}={nonce1}"},
                    follow_redirects=False,
                )
            self.assertEqual(ios_cb.status_code, 302)
            self.assertTrue(ios_cb.headers["location"].startswith("symoncontrol://oauth/callback?code="))
            ex_code = urllib.parse.parse_qs(urllib.parse.urlsplit(ios_cb.headers["location"]).query)["code"][0]

            ex = self.client.post("/api/auth/oauth/exchange", json={"code": ex_code})
            self.assertEqual(ex.status_code, 200)
            self.assertEqual(ex.json()["user"]["email"], "newgoogle@example.com")
            self.assertEqual(ex.json()["user"]["role"], "customer")
            # Replay rejected
            self.assertEqual(self.client.post("/api/auth/oauth/exchange", json={"code": ex_code}).status_code, 401)

    def test_04_owner_live_google_config_save_0600_hot_reload_and_clear(self) -> None:
        self.rt.auth_hook.set_password_for_email("gmcdonald@symoneural.com", "OwnerStrong!123")
        owner_tok, _ = self.rt.auth_hook.authenticate_and_create_session("gmcdonald@symoneural.com", "OwnerStrong!123")
        owner_hdr = {"Cookie": f"{SESSION_COOKIE_NAME}={owner_tok}"}

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SYMON_GOOGLE_OAUTH_CLIENT_ID", None)
            os.environ.pop("SYMON_GOOGLE_OAUTH_CLIENT_SECRET", None)
            os.environ.pop("SYMON_GOOGLE_OWNER_EMAILS", None)

            save = self.client.put(
                "/api/admin/auth-integrations/google",
                json={
                    "client_id": "999999-live.apps.googleusercontent.com",
                    "client_secret": "GOCSPX-live-secret-never-echo",
                    "owner_emails": "garrettmcdonald87@gmail.com",
                    "public_base_url": "https://symoneural.com",
                },
                headers=owner_hdr,
            )
            self.assertEqual(save.status_code, 200)
            self.assertNotIn("GOCSPX-live-secret-never-echo", save.text)
            self.assertTrue(save.json()["google"]["enabled"])
            self.assertTrue(self.client.get("/api/auth/oauth/providers").json()["providers"]["google"]["enabled"])

            vault = self.tmp_dir / "config" / "keyring.vault"
            self.assertTrue(vault.is_file())
            self.assertEqual(vault.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("GOCSPX-live-secret-never-echo", vault.read_text(encoding="utf-8"))
            self.assertFalse((self.tmp_dir / "config" / "google_oauth.env").exists())

            clr = self.client.put(
                "/api/admin/auth-integrations/google",
                json={"clear": True},
                headers=owner_hdr,
            )
            self.assertEqual(clr.status_code, 200)
            self.assertFalse(clr.json()["google"]["enabled"])
            self.assertFalse(self.client.get("/api/auth/oauth/providers").json()["providers"]["google"]["enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
