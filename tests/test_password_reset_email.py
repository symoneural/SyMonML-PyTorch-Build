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
from engine.api.hooks import email_hook
from engine.api.hooks.auth_hook import AuthAccessHook
from engine.api.hooks.billing_hook import BillingLedgerHook
from engine.api.routes import auth_and_access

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
    return app, rt


class PasswordResetEmailTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-pw-reset-")
        self.tmp_dir = Path(self._tmp.name)
        self.app, self.rt = _make_auth_app(self.tmp_dir)
        self.client = TestClient(self.app, client=("127.0.0.1", 50001))
        self.customer = self.rt.auth_hook.create_user(
            "alice@example.com",
            role="customer",
            password="OldPassword!123",
        )

    def tearDown(self) -> None:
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
