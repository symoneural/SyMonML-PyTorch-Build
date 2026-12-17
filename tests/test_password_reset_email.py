#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Tests for self-service password reset email delivery, anti-enumeration, and commercial site hygiene."""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api import dependencies
from engine.api.hooks import email_hook, github_oauth as gh
from engine.api.hooks.auth_hook import AuthAccessHook
from engine.api.hooks.auth_schema import OAUTH_NONCE_COOKIE_NAME, SESSION_COOKIE_NAME
from engine.api.hooks.billing_hook import BillingLedgerHook
from engine.api.routes import auth_and_access, oauth

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_auth_app(tmp_dir: Path) -> tuple[FastAPI, SimpleNamespace]:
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
    rt._check_password_reset_rate_limit = lambda ip, email: dependencies.check_password_reset_rate_limit(
        rt, ip, email
    )
    deps = dependencies.make_auth_dependencies(rt)
    rt.require_logged_in_user = deps["require_logged_in_user"]
    rt.require_logged_in_admin = deps["require_logged_in_admin"]
    rt.require_admin_auth = deps["require_admin_auth"]

    app = FastAPI()
    app.include_router(auth_and_access.build_router(rt))
    app.include_router(oauth.build_router(rt))
    return app, rt


class PasswordResetEmailTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-pw-reset-")
        self.tmp_dir = Path(self._tmp.name)
        self._prev_cfg_dir = os.environ.get("SYMON_CONFIG_DIR")
        os.environ["SYMON_CONFIG_DIR"] = str(self.tmp_dir / "config")
        self.app, self.rt = _make_auth_app(self.tmp_dir)
        self.client = TestClient(self.app, client=("127.0.0.1", 50001))
        self.customer = self.rt.auth_hook.create_user(
            "alice@example.com",
            role="customer",
            password="OldPassword!123",
        )

    def tearDown(self) -> None:
        if self._prev_cfg_dir is None:
            os.environ.pop("SYMON_CONFIG_DIR", None)
        else:
            os.environ["SYMON_CONFIG_DIR"] = self._prev_cfg_dir
        self._tmp.cleanup()

    def test_01_unconfigured_mail_fails_honestly_and_never_leaks_personal_email(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            for key in ("SYMON_RESEND_API_KEY", "SYMON_SMTP_HOST", "SYMON_SMTP_USER", "SYMON_SMTP_PASSWORD"):
                os.environ.pop(key, None)

            st = self.client.get("/api/auth/status").json()
            self.assertFalse(st["password_reset_email_enabled"])
            self.assertEqual(st["support_email"], "support@symoneural.com")

            res = self.client.post(
                "/api/auth/forgot-password",
                json={"email": "alice@example.com"},
                headers={"X-Forwarded-For": "198.51.100.10"},
            )
            self.assertEqual(res.status_code, 503)
            detail = res.json()["detail"]
            self.assertIn("support@symoneural.com", detail)
            self.assertNotIn("Sign in with GitHub", detail)
            self.assertNotIn("gmcdonald@", detail.lower())
            self.assertNotIn("set_password.sh", detail.lower())

    def test_02_forgot_password_resend_e2e_anti_enumeration_and_lockout_clear(self) -> None:
        sent_messages: list[dict[str, str]] = []

        def _fake_resend(cfg, *, to_email, subject, text_body, html_body):
            sent_messages.append(
                {
                    "from": cfg.mail_from,
                    "to": to_email,
                    "subject": subject,
                    "text": text_body,
                    "html": html_body,
                }
            )

        mail_env = {
            "SYMON_RESEND_API_KEY": "re_test_secret_never_leak",
            "SYMON_MAIL_FROM": "SyMoNeuRaL <no-reply@symoneural.com>",
            "SYMON_SUPPORT_EMAIL": "support@symoneural.com",
            "SYMON_PUBLIC_BASE_URL": "https://symoneural.com",
        }
        with mock.patch.dict(os.environ, mail_env), mock.patch.object(
            email_hook, "_send_via_resend", side_effect=_fake_resend
        ):
            st_resp = self.client.get("/api/auth/status")
            self.assertEqual(st_resp.status_code, 200)
            self.assertTrue(st_resp.json()["password_reset_email_enabled"])
            self.assertNotIn("re_test_secret_never_leak", st_resp.text)

            # Lock out alice with 10 failed login attempts first
            for _ in range(10):
                self.rt._record_login_result("198.51.100.22", "alice@example.com", success=False)
            locked = self.client.post(
                "/api/auth/login",
                json={"email": "alice@example.com", "password": "wrong"},
                headers={"X-Forwarded-For": "198.51.100.22"},
            )
            self.assertEqual(locked.status_code, 429)

            # Request reset for unknown email -> uniform 200, zero emails sent
            unknown_res = self.client.post(
                "/api/auth/forgot-password",
                json={"email": "nobody-here@example.com"},
                headers={"X-Forwarded-For": "198.51.100.22"},
            )
            self.assertEqual(unknown_res.status_code, 200)
            self.assertEqual(len(sent_messages), 0)

            # Request reset for active customer -> identical 200, 1 email sent with /symonchat/?setup= link
            known_res = self.client.post(
                "/api/auth/forgot-password",
                json={"email": "alice@example.com"},
                headers={"X-Forwarded-For": "198.51.100.22"},
            )
            self.assertEqual(known_res.status_code, 200)
            self.assertEqual(known_res.json(), unknown_res.json())
            self.assertEqual(len(sent_messages), 1)
            msg = sent_messages[0]
            self.assertEqual(msg["to"], "alice@example.com")
            self.assertIn("https://symoneural.com/symonchat/?setup=", msg["text"])
            self.assertIn("Reset Password", msg["html"])

            m = re.search(r"https://symoneural\.com/symonchat/\?setup=([A-Za-z0-9_-]+)", msg["text"])
            self.assertIsNotNone(m)
            raw_token = m.group(1)

            # Redeem single-use token -> resets password AND clears prior 429 lockout
            redeem = self.client.post(
                "/api/auth/setup-password",
                json={"token": raw_token, "new_password": "FreshCommercialPass!789"},
                headers={"X-Forwarded-For": "198.51.100.22"},
            )
            self.assertEqual(redeem.status_code, 200)

            # Token replay fails closed
            replay = self.client.post(
                "/api/auth/setup-password",
                json={"token": raw_token, "new_password": "AnotherPassword!789"},
                headers={"X-Forwarded-For": "198.51.100.22"},
            )
            self.assertEqual(replay.status_code, 400)

            # Sign in immediately with new password succeeds (lockout cleared)
            login = self.client.post(
                "/api/auth/login",
                json={"email": "alice@example.com", "password": "FreshCommercialPass!789"},
                headers={"X-Forwarded-For": "198.51.100.22"},
            )
            self.assertEqual(login.status_code, 200)
            self.assertEqual(login.json()["user"]["email"], "alice@example.com")

    def test_03_rate_limit_blocks_reset_flooding_and_smtp_transport_builds_message(self) -> None:
        sent_smtp: list[object] = []

        class _FakeSMTP:
            def __init__(self, host, port, timeout=12):
                self.host = host
                self.port = port

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def ehlo(self):
                return None

            def starttls(self, context=None):
                return None

            def login(self, user, password):
                self.user = user

            def send_message(self, message):
                sent_smtp.append(message)

        smtp_env = {
            "SYMON_RESEND_API_KEY": "",
            "SYMON_SMTP_HOST": "smtp.example.test",
            "SYMON_SMTP_PORT": "587",
            "SYMON_SMTP_USER": "no-reply@symoneural.com",
            "SYMON_SMTP_PASSWORD": "app-password-secret",
            "SYMON_SMTP_TLS": "starttls",
            "SYMON_PUBLIC_BASE_URL": "https://symoneural.com",
        }
        with mock.patch.dict(os.environ, smtp_env), mock.patch.object(email_hook.smtplib, "SMTP", _FakeSMTP):
            for idx in range(3):
                r = self.client.post(
                    "/api/auth/forgot-password",
                    json={"email": "alice@example.com"},
                    headers={"X-Forwarded-For": "198.51.100.99"},
                )
                self.assertEqual(r.status_code, 200, f"request {idx + 1} failed")
            # 4th request for same email within 15 min -> 429
            blocked = self.client.post(
                "/api/auth/forgot-password",
                json={"email": "alice@example.com"},
                headers={"X-Forwarded-For": "198.51.100.99"},
            )
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("Retry-After", blocked.headers)
            self.assertEqual(len(sent_smtp), 3)

    def test_04_commercial_site_hygiene_zero_personal_emails_zero_ai_hype_zero_triple_bangs(self) -> None:
        web_files = [REPO_ROOT / "portal" / "web" / "index.html", *(REPO_ROOT / "portal" / "web" / "src").rglob("*")]
        ai_word_re = re.compile(r"\b(?:artificial\s+intelligence|sovereign\s+native\s+ai|hosted\s+ai\s+mcp|industrial\s+ai\s+hardware)\b", re.IGNORECASE)
        for path in web_files:
            if not path.is_file() or path.suffix not in (".html", ".js", ".jsx", ".css"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotIn("gmcdonald@symoneural.com", text, f"Personal email found in {path}")
            self.assertNotIn("ben@symoneural.com", text, f"Personal email found in {path}")
            self.assertNotIn("set_password.sh", text, f"Internal script leaked in {path}")
            self.assertNotIn("!!!", text, f"Triple exclamation found in {path}")
            self.assertIsNone(ai_word_re.search(text), f"AI marketing phrasing found in {path}")

    def test_05_owner_only_live_auth_integrations_hot_reload_and_0600_storage(self) -> None:
        self.rt.auth_hook.set_password_for_email("gmcdonald@symoneural.com", "OwnerStrong!123")
        owner_tok, _ = self.rt.auth_hook.authenticate_and_create_session("gmcdonald@symoneural.com", "OwnerStrong!123")
        self.rt.auth_hook.create_user("ops-admin@example.com", role="admin", password="AdminStrong!123")
        admin_tok, _ = self.rt.auth_hook.authenticate_and_create_session("ops-admin@example.com", "AdminStrong!123")
        cust_tok, _ = self.rt.auth_hook.authenticate_and_create_session("alice@example.com", "OldPassword!123")

        owner_hdr = {"Cookie": f"{SESSION_COOKIE_NAME}={owner_tok}"}
        admin_hdr = {"Cookie": f"{SESSION_COOKIE_NAME}={admin_tok}"}
        cust_hdr = {"Cookie": f"{SESSION_COOKIE_NAME}={cust_tok}"}

        # Strict owner-only RBAC: anon 401, customer 403, non-owner admin 403
        self.assertEqual(self.client.get("/api/admin/auth-integrations").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/auth-integrations", headers=cust_hdr).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/auth-integrations", headers=admin_hdr).status_code, 403)

        env_keys = (
            "SYMON_GITHUB_OAUTH_CLIENT_ID",
            "SYMON_GITHUB_OAUTH_CLIENT_SECRET",
            "SYMON_GITHUB_OWNER_LOGINS",
            "SYMON_RESEND_API_KEY",
            "SYMON_SMTP_HOST",
            "SYMON_SMTP_USER",
            "SYMON_SMTP_PASSWORD",
        )
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in env_keys:
                os.environ.pop(k, None)

            # Owner saves GitHub OAuth -> instant hot-reload + 0600 file + zero secret echo
            gh_save = self.client.put(
                "/api/admin/auth-integrations/github",
                json={
                    "client_id": "Ov23liTestClientId",
                    "client_secret": "ghs_super_secret_never_echo",
                    "owner_logins": "@GarrettHandle",
                    "public_base_url": "https://symoneural.com",
                },
                headers=owner_hdr,
            )
            self.assertEqual(gh_save.status_code, 200)
            self.assertNotIn("ghs_super_secret_never_echo", gh_save.text)
            self.assertTrue(gh_save.json()["github"]["enabled"])
            self.assertTrue(gh_save.json()["github"]["has_client_secret"])

            vault = self.tmp_dir / "config" / "keyring.vault"
            self.assertTrue(vault.is_file())
            self.assertEqual(vault.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("ghs_super_secret_never_echo", vault.read_text(encoding="utf-8"))
            self.assertFalse((self.tmp_dir / "config" / "github_oauth.env").exists())

            # Public discovery flips enabled=True immediately without restart
            self.assertTrue(self.client.get("/api/auth/oauth/providers").json()["providers"]["github"]["enabled"])

            # Blank secret on subsequent update preserves saved secret
            gh_upd = self.client.put(
                "/api/admin/auth-integrations/github",
                json={
                    "client_id": "Ov23liTestClientId",
                    "client_secret": "",
                    "owner_logins": "garretthandle, secondowner",
                    "public_base_url": "https://symoneural.com",
                },
                headers=owner_hdr,
            )
            self.assertEqual(gh_upd.status_code, 200)
            self.assertTrue(gh_upd.json()["github"]["enabled"])

            # Clear disables GitHub OAuth immediately
            gh_clear = self.client.put(
                "/api/admin/auth-integrations/github",
                json={"clear": True},
                headers=owner_hdr,
            )
            self.assertEqual(gh_clear.status_code, 200)
            self.assertFalse(gh_clear.json()["github"]["enabled"])
            self.assertFalse(self.client.get("/api/auth/oauth/providers").json()["providers"]["github"]["enabled"])

            # Owner saves Resend Email -> instant hot-reload + 0600 file + Send Test Email works
            sent: list[str] = []
            with mock.patch.object(email_hook, "_send_via_resend", side_effect=lambda cfg, **kw: sent.append(kw["to_email"])):
                mail_save = self.client.put(
                    "/api/admin/auth-integrations/email",
                    json={
                        "provider": "resend",
                        "resend_api_key": "re_secret_never_echo_999",
                        "mail_from": "SyMoNeuRaL <no-reply@symoneural.com>",
                        "support_email": "support@symoneural.com",
                        "public_base_url": "https://symoneural.com",
                    },
                    headers=owner_hdr,
                )
                self.assertEqual(mail_save.status_code, 200)
                self.assertNotIn("re_secret_never_echo_999", mail_save.text)
                self.assertTrue(mail_save.json()["email"]["enabled"])
                self.assertEqual(mail_save.json()["email"]["provider"], "resend")
                self.assertTrue(self.client.get("/api/auth/status").json()["password_reset_email_enabled"])

                vault = self.tmp_dir / "config" / "keyring.vault"
                self.assertTrue(vault.is_file())
                self.assertEqual(vault.stat().st_mode & 0o777, 0o600)
                self.assertNotIn("re_secret_never_echo_999", vault.read_text(encoding="utf-8"))
                self.assertFalse((self.tmp_dir / "config" / "mail.env").exists())

                test_send = self.client.post(
                    "/api/admin/auth-integrations/email/test",
                    json={},
                    headers=owner_hdr,
                )
                self.assertEqual(test_send.status_code, 200)
                self.assertEqual(test_send.json()["sent_to"], "gmcdonald@symoneural.com")
                self.assertEqual(sent, ["gmcdonald@symoneural.com"])

    def test_06_one_click_github_app_manifest_flow_auto_saves_and_activates(self) -> None:
        import urllib.parse

        self.rt.auth_hook.set_password_for_email("gmcdonald@symoneural.com", "OwnerStrong!123")
        owner_tok, _ = self.rt.auth_hook.authenticate_and_create_session("gmcdonald@symoneural.com", "OwnerStrong!123")
        owner_hdr = {"Cookie": f"{SESSION_COOKIE_NAME}={owner_tok}", "X-Forwarded-Proto": "https", "Host": "symoneural.com"}

        with mock.patch.dict(os.environ, {}, clear=False):
            for k in ("SYMON_GITHUB_OAUTH_CLIENT_ID", "SYMON_GITHUB_OAUTH_CLIENT_SECRET", "SYMON_GITHUB_OWNER_LOGINS"):
                os.environ.pop(k, None)

            init_res = self.client.post("/api/admin/auth-integrations/github/manifest-init", json={}, headers=owner_hdr)
            self.assertEqual(init_res.status_code, 200)
            body = init_res.json()
            self.assertTrue(body["action_url"].startswith("https://github.com/settings/apps/new?state="))
            self.assertEqual(body["manifest"]["callback_urls"], ["https://symoneural.com/api/auth/github/callback"])
            self.assertEqual(body["manifest"]["default_permissions"], {"emails": "read"})
            self.assertFalse(body["manifest"]["hook_attributes"]["active"])

            state = urllib.parse.parse_qs(urllib.parse.urlsplit(body["action_url"]).query)["state"][0]
            nonce = init_res.cookies.get(OAUTH_NONCE_COOKIE_NAME)
            self.assertTrue(nonce)

            fake_creds = {
                "client_id": "Iv23liManifestAppId",
                "client_secret": "ghs_manifest_secret_never_leak",
                "owner_login": "SyMoNSaYsLLC",
                "app_name": "SyMoNeuRaL Sign-In",
                "html_url": "https://github.com/apps/symoneural-sign-in",
            }
            cb_hdr = {
                "Cookie": f"{SESSION_COOKIE_NAME}={owner_tok}; {OAUTH_NONCE_COOKIE_NAME}={nonce}",
                "X-Forwarded-Proto": "https",
                "Host": "symoneural.com",
            }
            with mock.patch.object(gh, "exchange_github_manifest_code", return_value=fake_creds):
                cb = self.client.get(
                    f"/api/admin/auth-integrations/github/manifest-callback?code=manifest_code_123&state={state}",
                    headers=cb_hdr,
                    follow_redirects=False,
                )
            self.assertEqual(cb.status_code, 303)
            self.assertEqual(cb.headers["location"], "/administration/settings/?github_connected=1")

            # Public GitHub OAuth discovery immediately flips enabled=True and auto-mapped owner login!
            self.assertTrue(self.client.get("/api/auth/oauth/providers").json()["providers"]["github"]["enabled"])
            cfg = gh.load_github_oauth_config()
            self.assertEqual(cfg.client_id, "Iv23liManifestAppId")
            self.assertIn("symonsaysllc", cfg.owner_logins)

            # Replaying the same manifest state fails closed
            replay = self.client.get(
                f"/api/admin/auth-integrations/github/manifest-callback?code=manifest_code_123&state={state}",
                headers=cb_hdr,
                follow_redirects=False,
            )
            self.assertEqual(replay.status_code, 303)
            self.assertIn("github_error=", replay.headers["location"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
