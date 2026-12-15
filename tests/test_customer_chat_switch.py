#!/usr/bin/env python3
"""Regression tests for the Administration-controlled Customer Chat switch.

Covers the full server-side contract for the switch introduced alongside the
Settings tab in Administration:

    1. Default state is ON and advertised by both /api/chat/status and
       /api/auth/status without a logged-in session.
    2. A non-admin (customer) cannot change it — PUT returns 403 and the DB
       value is untouched.
    3. An admin can toggle it OFF and back ON; changes persist via sqlite,
       and settings_audit records old/new/by/when for each change.
    4. When OFF, a customer POST to /v1/chat/completions is refused with
       HTTP 503 BEFORE inference, tool dispatch, or token debit — so the
       wallet balance is unchanged.
    5. When OFF, owners/admins still bypass the switch (team quality probes).
    6. When re-enabled, a customer request is accepted again and meters.

The test deliberately avoids spinning up a fake upstream `/v1/completions`
server when probing the OFF path, because the whole point of the switch is
that no request ever reaches the upstream model. For the ON-path re-check
after re-enabling, a minimal in-process fake llama-server mirrors the shape
used by tests/test_billing_and_metering.py.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("SYMON_AUTOLOAD", "0")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from engine.api.hooks.auth_hook import (  # noqa: E402
    AuthAccessHook,
    SETTING_CUSTOMER_CHAT_ENABLED,
)
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402


# --- Minimal fake llama-server used only on the re-enable path. ---------
# IMPORTANT: cpp_chat_completion in engine/api/hooks/cpp_hook.py posts to
# `/v1/completions` (the plain-completions endpoint), NOT `/v1/chat/completions`,
# and then reads `choices[0].text` and wraps it as a chat.completion. So this
# fake must return the completions payload shape (text in `choices[0].text`),
# not the chat-completion shape (text in `choices[0].message.content`). The
# wrapper writes `{"message": {"content": <stripped text>}}` back out, which
# is what the real /v1/chat/completions handler returns to the client.
class _FakeLlamaHandler(BaseHTTPRequestHandler):
    prompt_tokens = 4
    completion_tokens = 4
    reply_text = "OK"

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/v1/models":
            body = json.dumps({"data": [{"id": "fake-model"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        _ = self.rfile.read(length)
        # /v1/completions shape — matches what llama-server actually returns.
        body = {
            "id": "cmpl-fake",
            "object": "text_completion",
            "created": 0,
            "model": "fake-model",
            "choices": [
                {
                    "index": 0,
                    "text": self.reply_text,
                    "finish_reason": "stop",
                    "logprobs": None,
                }
            ],
            "usage": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens,
            },
        }
        raw = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class CustomerChatSwitchTests(unittest.TestCase):
    """End-to-end tests for the Customer Chat server-side on/off switch."""

    @classmethod
    def setUpClass(cls) -> None:
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        from engine.api import app as api_module  # noqa: E402

        cls.api_module = api_module

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = Path(tmp.name)

        self.auth = AuthAccessHook(tmp_path / "auth.sqlite3")
        self.billing = BillingLedgerHook(tmp_path / "billing.sqlite3")

        orig_auth = self.api_module.auth_hook
        orig_bill = self.api_module.billing_hook
        self.api_module.auth_hook = self.auth
        self.api_module.billing_hook = self.billing

        def _restore_hooks() -> None:
            self.api_module.auth_hook = orig_auth
            self.api_module.billing_hook = orig_bill

        self.addCleanup(_restore_hooks)

        self.client = TestClient(self.api_module.app)
        self.addCleanup(self.client.close)

    # --- helpers -----------------------------------------------------
    def _register_customer(self, email: str, password: str = "StrongPass!123") -> tuple[str, dict]:
        token, user = self.auth.register_customer(email, password)
        return token, user

    def _create_admin(self, email: str, role: str = "admin", password: str = "StrongPass!123") -> tuple[str, dict]:
        self.auth.create_user(email, role=role, password=password)
        token, user = self.auth.authenticate_and_create_session(email, password)
        return token, user

    def _logged_in(self, token: str) -> TestClient:
        c = TestClient(self.api_module.app)
        c.cookies.set("symon_session", token)
        self.addCleanup(c.close)
        return c

    # --- tests -------------------------------------------------------
    def test_default_customer_chat_is_on_and_advertised(self) -> None:
        """Freshly seeded DB keeps the production default: Customer Chat is ON."""
        r = self.client.get("/api/chat/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["customer_chat_enabled"])
        self.assertIsNone(data["message"])
        self.assertEqual(data["label"], "Customer Chat")

        r2 = self.client.get("/api/auth/status")
        self.assertEqual(r2.status_code, 200)
        self.assertIn("customer_chat_status", r2.json())
        self.assertTrue(r2.json()["customer_chat_status"]["customer_chat_enabled"])

    def test_customer_cannot_change_switch(self) -> None:
        """A customer session gets 403 on PUT and the DB stays ON."""
        tok, _user = self._register_customer("qa-switch-cust@example.test")
        c = self._logged_in(tok)

        r_get = c.get("/api/admin/settings")
        self.assertEqual(r_get.status_code, 403, r_get.text)

        r_put = c.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": False, "note": "cust-attempt"},
        )
        self.assertEqual(r_put.status_code, 403, r_put.text)

        # DB untouched — no audit row, value still ON.
        self.assertTrue(self.auth.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True))
        self.assertEqual(self.auth.list_settings_audit(SETTING_CUSTOMER_CHAT_ENABLED), [])

    def test_admin_can_toggle_switch_with_audit(self) -> None:
        """Admin flips OFF and back ON; two audit rows recorded, newest first."""
        tok, admin = self._create_admin("qa-switch-admin@example.test", role="admin")
        c = self._logged_in(tok)

        r_off = c.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": False, "note": "pause for upgrade"},
        )
        self.assertEqual(r_off.status_code, 200, r_off.text)
        self.assertTrue(r_off.json()["change"]["changed"])
        self.assertEqual(r_off.json()["change"]["new_value"], "0")
        self.assertFalse(self.auth.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True))

        # Persistence survives a brand-new hook instance pointed at the same DB file.
        fresh = AuthAccessHook(Path(self.auth.db_path))
        self.assertFalse(fresh.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True))

        r_on = c.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": True, "note": "upgrade done"},
        )
        self.assertEqual(r_on.status_code, 200, r_on.text)
        self.assertTrue(r_on.json()["change"]["changed"])
        self.assertTrue(self.auth.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True))

        audit = self.auth.list_settings_audit(SETTING_CUSTOMER_CHAT_ENABLED)
        self.assertEqual(len(audit), 2)
        # Newest first: ON came after OFF.
        self.assertEqual(audit[0]["new_value"], "1")
        self.assertEqual(audit[0]["old_value"], "0")
        self.assertEqual(audit[1]["new_value"], "0")
        self.assertEqual(audit[1]["old_value"], "1")
        self.assertEqual(audit[0]["changed_by_email"], "qa-switch-admin@example.test")

        # Idempotent save: setting to ON again is a no-op (no new audit row).
        r_noop = c.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": True, "note": "still on"},
        )
        self.assertEqual(r_noop.status_code, 200)
        self.assertFalse(r_noop.json()["change"]["changed"])
        self.assertEqual(len(self.auth.list_settings_audit(SETTING_CUSTOMER_CHAT_ENABLED)), 2)

    def test_disabled_switch_refuses_customer_chat_with_zero_tokens_touched(self) -> None:
        """OFF means POST /v1/chat/completions returns 503 with no inference and no wallet debit."""
        tok_admin, _ = self._create_admin("qa-switch-off-admin@example.test", role="admin")
        c_admin = self._logged_in(tok_admin)
        r = c_admin.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": False, "note": "test off"},
        )
        self.assertEqual(r.status_code, 200)

        tok_cust, user_cust = self._register_customer("qa-switch-off-cust@example.test")
        self.billing.credit_tokens(
            user_id=user_cust["id"], email=user_cust["email"], tokens=1000, kind="admin_grant", note="seed"
        )
        pre_balance = self.billing.get_balance(user_cust["id"])
        self.assertEqual(pre_balance, 1000)

        c_cust = self._logged_in(tok_cust)
        r_chat = c_cust.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hello"}], "stream": False},
        )
        self.assertEqual(r_chat.status_code, 503, r_chat.text)
        detail = r_chat.json().get("detail") or ""
        self.assertIn("temporarily unavailable", detail.lower())

        # No wallet motion: switch rejected the request before billing_hook ran.
        self.assertEqual(self.billing.get_balance(user_cust["id"]), pre_balance)
        chat_usage = [e for e in self.billing.get_ledger(user_id=user_cust["id"]) if e["kind"] == "chat_usage"]
        self.assertEqual(chat_usage, [], "No chat_usage ledger entry should be written when switch is OFF")

    def test_admin_bypasses_switch_while_customers_are_blocked(self) -> None:
        """Owners/admins keep their chat probes working while the switch is OFF.

        The admin request still needs an upstream model, so we point CPP_BASE_URL at
        a tiny in-process fake llama-server that always returns 'OK'.
        """
        tok_admin, _ = self._create_admin("qa-switch-bypass-admin@example.test", role="admin")
        c_admin = self._logged_in(tok_admin)
        self.assertEqual(
            c_admin.put(
                "/api/admin/settings/customer_chat_enabled",
                json={"enabled": False, "note": "customers paused"},
            ).status_code,
            200,
        )

        fake_port = _free_port()
        server = ThreadingHTTPServer(("127.0.0.1", fake_port), _FakeLlamaHandler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        old = {k: os.environ.get(k) for k in ("CPP_BASE_URL", "SYMON_CHAT_DEFAULT_BACKEND")}
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{fake_port}"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        orig_backend = self.api_module.CHAT_DEFAULT_BACKEND
        self.api_module.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore() -> None:
            self.api_module.CHAT_DEFAULT_BACKEND = orig_backend
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.addCleanup(_restore)

        r = c_admin.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "probe"}], "stream": False},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["choices"][0]["message"]["content"], "OK")

    def test_reenabling_switch_restores_streaming_and_metering(self) -> None:
        """A customer request succeeds and debits tokens once the admin turns chat back ON."""
        tok_admin, _ = self._create_admin("qa-switch-roundtrip-admin@example.test", role="admin")
        c_admin = self._logged_in(tok_admin)
        c_admin.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": False, "note": "down"},
        )

        tok_cust, user_cust = self._register_customer("qa-switch-roundtrip-cust@example.test")
        self.billing.credit_tokens(
            user_id=user_cust["id"], email=user_cust["email"], tokens=100, kind="admin_grant", note="seed"
        )
        c_cust = self._logged_in(tok_cust)
        r_blocked = c_cust.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hi"}], "stream": False},
        )
        self.assertEqual(r_blocked.status_code, 503)
        self.assertEqual(self.billing.get_balance(user_cust["id"]), 100)

        # Admin turns it back ON.
        c_admin.put(
            "/api/admin/settings/customer_chat_enabled",
            json={"enabled": True, "note": "up"},
        )
        self.assertTrue(self.auth.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True))

        # Fake upstream model for the second call.
        fake_port = _free_port()
        server = ThreadingHTTPServer(("127.0.0.1", fake_port), _FakeLlamaHandler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        old = {k: os.environ.get(k) for k in ("CPP_BASE_URL", "SYMON_CHAT_DEFAULT_BACKEND")}
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{fake_port}"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        orig_backend = self.api_module.CHAT_DEFAULT_BACKEND
        self.api_module.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore() -> None:
            self.api_module.CHAT_DEFAULT_BACKEND = orig_backend
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.addCleanup(_restore)

        r_ok = c_cust.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hi again"}], "stream": False},
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        after = self.billing.get_balance(user_cust["id"])
        # Meter must have fired exactly once on this reopened request.
        self.assertLess(after, 100, "re-enabled chat must meter tokens")
        chat_usage = [e for e in self.billing.get_ledger(user_id=user_cust["id"]) if e["kind"] == "chat_usage"]
        self.assertEqual(len(chat_usage), 1, "exactly one chat_usage entry after re-enable")

    def test_status_reflects_customer_switch_and_model_activation(self) -> None:
        """GET /api/chat/status and /v1/models reflect disabled Customer Chat and disabled models."""
        tok_admin, _ = self._create_admin("qa-status-admin@example.test", role="admin")
        c_admin = self._logged_in(tok_admin)

        fake_port = _free_port()
        server = ThreadingHTTPServer(("127.0.0.1", fake_port), _FakeLlamaHandler)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)

        old = {k: os.environ.get(k) for k in ("CPP_BASE_URL", "SYMON_CHAT_DEFAULT_BACKEND")}
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{fake_port}"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        orig_backend = self.api_module.CHAT_DEFAULT_BACKEND
        self.api_module.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore() -> None:
            self.api_module.CHAT_DEFAULT_BACKEND = orig_backend
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.addCleanup(_restore)

        # Flip Customer Chat OFF -> /api/chat/status reports customer_chat_available=False, admin_chat_available=True
        self.assertEqual(
            c_admin.put("/api/admin/settings/customer_chat_enabled", json={"enabled": False}).status_code,
            200,
        )
        s_off = self.client.get("/api/chat/status").json()
        self.assertFalse(s_off["customer_chat_enabled"])
        self.assertFalse(s_off["customer_chat_available"])
        self.assertTrue(s_off["admin_chat_available"])
        self.assertTrue(s_off["backend_ready"])
        self.assertTrue(s_off["active_model_enabled"])
        self.assertEqual(s_off["unavailable_reason"], "customer_chat_disabled")

        # Turn Customer Chat ON, then disable symon-27b in Models -> both admin & customer unavailable
        self.assertEqual(
            c_admin.put("/api/admin/settings/customer_chat_enabled", json={"enabled": True}).status_code,
            200,
        )
        self.assertEqual(
            c_admin.put("/api/admin/models/symon-27b", json={"enabled": False}).status_code,
            200,
        )
        s_mod_off = self.client.get("/api/chat/status").json()
        self.assertFalse(s_mod_off["active_model_enabled"])
        self.assertFalse(s_mod_off["customer_chat_available"])
        self.assertFalse(s_mod_off["admin_chat_available"])
        self.assertEqual(s_mod_off["unavailable_reason"], "model_disabled")

        v1m = self.client.get("/v1/models").json()
        self.assertEqual(v1m["commissioned_models"], [])
        if v1m["data"]:
            self.assertTrue(all(item["enabled"] is False for item in v1m["data"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
