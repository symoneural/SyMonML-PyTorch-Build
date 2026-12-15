#!/usr/bin/env python3
"""Sign-in parity tests for /api/auth/login across chat, administration, and root contexts.

Direct hypothesis test for Garrett's "Admin OK, Chat denied as gmcdonald" symptom.
If parity holds in isolation (same cookie shape, same /api/auth/me, same 401 shape),
the gmcdonald issue cannot live in this engine code path and must be data-side or
client-cache-side (e.g., stale cookie, nginx/portal rewrite, DB role mismatch).

Fixture pattern mirrors tests/test_billing_and_metering.py: env set BEFORE importing
engine.api.app, temp SQLite auth DB, no GPU, no live services.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

# ---- Guardrails: must be set BEFORE importing engine.api.app ----
os.environ.setdefault("SYMON_AUTOLOAD", "0")
os.environ["SYMON_AUTOLOAD"] = "0"
os.environ["CUDA_VISIBLE_DEVICES"] = ""
_SIGNIN_PARITY_TMP = tempfile.TemporaryDirectory(prefix="symon-signin-parity-")
os.environ["SYMON_AUTH_DB"] = str(Path(_SIGNIN_PARITY_TMP.name) / "auth_bootstrap.sqlite3")

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from engine.api.hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from engine.api import app as api_module  # noqa: E402


LOGIN_URL = "/api/auth/login"
ME_URL = "/api/auth/me"

CONTEXT_ORIGINS = {
    "root": "http://127.0.0.1:8000/",
    "chat": "http://127.0.0.1:8000/symonchat/",
    "admin": "http://127.0.0.1:8000/administration/",
}

QA_EMAIL = "qa-parity@example.test"
QA_PASS = "GoodPass!123"


class SignInParityTests(unittest.TestCase):
    """Verify /api/auth/login is strictly origin-agnostic at the engine layer."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

        # Fresh per-test DBs; monkey-patch module-level hooks so endpoints use them
        # (the module-level singletons were bound at import time against the bootstrap env).
        self.auth = AuthAccessHook(self.tmp / "auth.sqlite3")
        self.billing = BillingLedgerHook(self.tmp / "billing.sqlite3")

        orig_auth = api_module.auth_hook
        orig_bill = api_module.billing_hook
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.billing_hook = orig_bill

        self.addCleanup(_restore)

    # --- Helpers ----------------------------------------------------------

    def _client(self) -> TestClient:
        """Fresh TestClient (no cookie jar reuse between contexts)."""
        return TestClient(api_module.app)

    def _login(
        self,
        email: str,
        password: str,
        origin: str,
        *,
        x_forwarded_proto: str | None = None,
    ):
        client = self._client()
        headers = {"Origin": origin, "Referer": origin}
        if x_forwarded_proto:
            headers["x-forwarded-proto"] = x_forwarded_proto
        resp = client.post(LOGIN_URL, json={"email": email, "password": password}, headers=headers)
        return client, resp

    def _me(self, token: str) -> dict:
        client = self._client()
        client.cookies.set(SESSION_COOKIE_NAME, token)
        return client.get(ME_URL).json()

    def _set_cookie_header(self, resp) -> str:
        # httpx returns headers as a multi-dict; iterate for the raw symon_session line
        for name, value in resp.headers.items():
            if name.lower() == "set-cookie" and value.lower().startswith(f"{SESSION_COOKIE_NAME}="):
                return value
        # Fall back to .raw / .multi_items if available
        for name, value in resp.headers.raw if hasattr(resp.headers, "raw") else []:
            if name.decode().lower() == "set-cookie" and value.decode().lower().startswith(f"{SESSION_COOKIE_NAME}="):
                return value.decode()
        self.fail(f"No Set-Cookie for {SESSION_COOKIE_NAME} in {dict(resp.headers)}")

    def _register_customer(self, email: str = QA_EMAIL, password: str = QA_PASS):
        return self.auth.register_customer(email, password)

    # --- Tests ------------------------------------------------------------

    def test_login_payload_identical_response(self) -> None:
        """Same body + different Origin -> same 200, same cookie shape, same /api/auth/me."""
        self._register_customer()

        bodies: list[dict] = []
        cookie_tokens: list[str] = []
        me_payloads: list[dict] = []

        for ctx_name, origin in CONTEXT_ORIGINS.items():
            client, resp = self._login(QA_EMAIL, QA_PASS, origin)
            self.assertEqual(
                resp.status_code, 200,
                msg=f"[{ctx_name}] expected 200 from {origin}, got {resp.status_code}: {resp.text}"
            )
            body = resp.json()
            bodies.append(body)

            jar_token = client.cookies.get(SESSION_COOKIE_NAME)
            self.assertIsNotNone(jar_token, msg=f"[{ctx_name}] missing {SESSION_COOKIE_NAME} cookie")
            cookie_tokens.append(jar_token)

            me_payloads.append(self._me(jar_token))

        # Engine should never vary the session-token length by Origin.
        lengths = [len(t) for t in cookie_tokens]
        self.assertEqual(len(set(lengths)), 1, msg=f"Cookie value length drifted by context: {lengths}")

        # Token values differ between logins (fresh session each time), but the user payload must not.
        for ctx_name, body in zip(CONTEXT_ORIGINS, bodies):
            self.assertTrue(body.get("ok"), msg=f"[{ctx_name}] login body missing ok=True: {body}")
            self.assertIn("user", body, msg=f"[{ctx_name}] login body missing user")

        base_user = {k: bodies[0]["user"][k] for k in ("id", "email", "role", "active")}
        for ctx_name, body in zip(CONTEXT_ORIGINS, bodies):
            sub = {k: body["user"][k] for k in ("id", "email", "role", "active")}
            self.assertEqual(sub, base_user, msg=f"[{ctx_name}] login user payload drifted: {sub} vs {base_user}")

        # /api/auth/me shape must also be identical across contexts.
        base_me_user = {k: me_payloads[0]["user"][k] for k in ("id", "email", "role", "active")}
        for ctx_name, me in zip(CONTEXT_ORIGINS, me_payloads):
            self.assertTrue(me.get("authenticated"), msg=f"[{ctx_name}] /api/auth/me not authenticated: {me}")
            sub_me = {k: me["user"][k] for k in ("id", "email", "role", "active")}
            self.assertEqual(sub_me, base_me_user, msg=f"[{ctx_name}] /me user drifted: {sub_me} vs {base_me_user}")

    def test_login_wrong_password_uniform_401(self) -> None:
        """Wrong password -> identical 401 + identical detail from every context."""
        self._register_customer()
        details: list[tuple[int, str]] = []
        for ctx_name, origin in CONTEXT_ORIGINS.items():
            _, resp = self._login(QA_EMAIL, "WRONG-nope-!!", origin)
            self.assertEqual(
                resp.status_code, 401,
                msg=f"[{ctx_name}] expected 401 for wrong pw, got {resp.status_code}: {resp.text}",
            )
            payload = resp.json()
            details.append((resp.status_code, payload.get("detail", "")))
        self.assertEqual(
            len(set(details)), 1,
            msg=f"401 shape diverged across contexts: {details}",
        )

    def test_login_with_unknown_email_uniform_401(self) -> None:
        """Nonexistent email -> identical 401 + identical detail from every context."""
        self._register_customer()  # unrelated account to populate DB
        details: list[tuple[int, str]] = []
        for ctx_name, origin in CONTEXT_ORIGINS.items():
            _, resp = self._login("does-not-exist@example.test", "WhoCares?1", origin)
            self.assertEqual(
                resp.status_code, 401,
                msg=f"[{ctx_name}] expected 401 for unknown email, got {resp.status_code}: {resp.text}",
            )
            payload = resp.json()
            details.append((resp.status_code, payload.get("detail", "")))
        self.assertEqual(
            len(set(details)), 1,
            msg=f"401 shape diverged across contexts: {details}",
        )

    def test_customer_can_login_and_hit_auth_me_from_any_context(self) -> None:
        """A role='customer' account must successfully auth + /api/auth/me from every context.

        This guards specifically against role-based login denial for customers,
        which would produce Garrett's "Admin OK, Chat denied as gmcdonald" symptom.
        """
        _, user = self._register_customer("gmcdonald-like@example.test", "AnotherStrong!1")
        self.assertEqual(user["role"], "customer", msg=f"Fixture should be customer: {user}")

        for ctx_name, origin in CONTEXT_ORIGINS.items():
            client, resp = self._login("gmcdonald-like@example.test", "AnotherStrong!1", origin)
            self.assertEqual(
                resp.status_code, 200,
                msg=f"[{ctx_name}] customer login was DENIED from this context: "
                    f"status={resp.status_code} body={resp.text}. "
                    f"This matches Garrett's gmcdonald symptom.",
            )
            body = resp.json()
            self.assertEqual(body["user"]["role"], "customer")
            self.assertTrue(body["user"]["active"])

            jar_token = client.cookies.get(SESSION_COOKIE_NAME)
            me = self._me(jar_token)
            self.assertTrue(me.get("authenticated"), msg=f"[{ctx_name}] customer /me not authenticated")
            self.assertEqual(
                me["user"]["role"], "customer",
                msg=f"[{ctx_name}] /me role drifted from 'customer' -> {me['user']['role']}",
            )

    def test_login_sets_session_cookie_with_lax_samesite_and_httponly(self) -> None:
        """Set-Cookie must carry HttpOnly + SameSite=Lax + Path=/; Secure only on https."""
        self._register_customer()

        # http (no x-forwarded-proto) — secure flag must NOT be set
        _, http_resp = self._login(QA_EMAIL, QA_PASS, CONTEXT_ORIGINS["root"])
        self.assertEqual(http_resp.status_code, 200)
        http_cookie = self._set_cookie_header(http_resp).lower()
        self.assertIn("httponly", http_cookie, msg=f"HttpOnly missing: {http_cookie}")
        self.assertIn("samesite=lax", http_cookie, msg=f"SameSite=Lax missing: {http_cookie}")
        self.assertIn("path=/", http_cookie, msg=f"Path=/ missing: {http_cookie}")
        self.assertNotIn(" secure", f" {http_cookie}", msg=f"Secure should NOT be set on plain http: {http_cookie}")

        # https via x-forwarded-proto — secure flag MUST be set
        _, https_resp = self._login(
            QA_EMAIL, QA_PASS, CONTEXT_ORIGINS["root"], x_forwarded_proto="https"
        )
        self.assertEqual(https_resp.status_code, 200)
        https_cookie = self._set_cookie_header(https_resp).lower()
        self.assertIn("httponly", https_cookie)
        self.assertIn("samesite=lax", https_cookie)
        self.assertIn("path=/", https_cookie)
        self.assertIn("secure", https_cookie, msg=f"Secure missing under x-forwarded-proto=https: {https_cookie}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
