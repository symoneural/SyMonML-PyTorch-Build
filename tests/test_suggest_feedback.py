#!/usr/bin/env python3
"""API, anti-spam, RBAC, backup & Chromium browser end-to-end tests for /suggest.

Safety guarantees:
  - Uses strictly isolated temporary SQLite databases (auth, billing, feedback) and
    temporary dist output / Chrome profile; never modifies live databases or wallets.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.backup_hook import discover_databases  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from engine.api.hooks.feedback_hook import FeedbackInboxHook  # noqa: E402
from tests._browser_harness import build_vite_bundle  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _find_chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


class TestSuggestFeedbackApi(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-suggest-api-")
        self.tmp_dir = Path(self._tmp.name)
        self.auth_db = self.tmp_dir / "symon_auth.sqlite3"
        self.billing_db = self.tmp_dir / "symon_billing.sqlite3"
        self.feedback_db = self.tmp_dir / "symon_feedback.sqlite3"

        self._old_env = {
            k: os.environ.get(k)
            for k in ("SYMON_AUTH_DB", "SYMON_BILLING_DB", "SYMON_FEEDBACK_DB", "SYMON_AUTOLOAD", "SYMON_REQUIRE_AUTH", "SYMON_FEEDBACK_BURST_MAX")
        }
        os.environ["SYMON_AUTH_DB"] = str(self.auth_db)
        os.environ["SYMON_BILLING_DB"] = str(self.billing_db)
        os.environ["SYMON_FEEDBACK_DB"] = str(self.feedback_db)
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["SYMON_REQUIRE_AUTH"] = "1"
        os.environ["SYMON_FEEDBACK_BURST_MAX"] = "3"

        self.auth = AuthAccessHook(self.auth_db)
        self.billing = BillingLedgerHook(self.billing_db)
        self.feedback = FeedbackInboxHook(self.feedback_db)

        self.owner = self.auth.create_user("owner-fb@example.test", role="owner", password="OwnerPass!123")
        self.cust_a = self.auth.create_user("cust-a@example.test", role="customer", password="CustAPass!123")
        self.cust_b = self.auth.create_user("cust-b@example.test", role="customer", password="CustBPass!123")
        self.billing.get_wallet(self.cust_a["id"], self.cust_a["email"])
        self.billing.get_wallet(self.cust_b["id"], self.cust_b["email"])

        self.tok_owner, _ = self.auth.authenticate_and_create_session("owner-fb@example.test", "OwnerPass!123")
        self.tok_a, _ = self.auth.authenticate_and_create_session("cust-a@example.test", "CustAPass!123")
        self.tok_b, _ = self.auth.authenticate_and_create_session("cust-b@example.test", "CustBPass!123")

        import engine.api.app as api_module
        importlib.reload(api_module)
        self.api_module = api_module
        self._orig_hooks = (api_module.auth_hook, api_module.billing_hook, api_module.feedback_hook)
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        api_module.feedback_hook = self.feedback

    def tearDown(self) -> None:
        self.api_module.auth_hook, self.api_module.billing_hook, self.api_module.feedback_hook = self._orig_hooks
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def _client(self, token: str | None = None) -> TestClient:
        c = TestClient(self.api_module.app)
        if token:
            c.cookies.set("symon_session", token)
        return c

    def test_first_party_suggest_tool_zero_tokens_consent_antispam_and_admin_inbox(self) -> None:
        # Anonymous users cannot organize, submit, read, or inspect admin inbox
        anon = self._client()
        self.assertEqual(anon.post("/api/feedback/organize", json={"text": "/suggest Add dark mode"}).status_code, 401)
        self.assertEqual(anon.post("/api/feedback", json={"category": "feature_request", "title": "Test", "description": "Testing details"}).status_code, 401)
        self.assertEqual(anon.get("/api/feedback/mine").status_code, 401)
        self.assertEqual(anon.get("/api/admin/feedback").status_code, 401)

        ca = self._client(self.tok_a)
        # First-party /suggest tool exposed as connected by default
        conn_res = ca.get("/api/chat/connectors")
        self.assertEqual(conn_res.status_code, 200)
        by_id = {x["id"]: x for x in conn_res.json()["connectors"]}
        self.assertIn("symon_suggest", by_id)
        self.assertEqual(by_id["symon_suggest"]["state"], "connected")
        self.assertTrue(by_id["symon_suggest"]["wired_to_symon"])

        # Zero-balance customer (0 tokens!) can invoke /suggest over /v1/chat/completions without 402 or debit
        self.assertEqual(self.billing.get_balance(self.cust_a["id"], self.cust_a["email"]), 0)
        chat_res = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "/suggest Add CSV export to usage history"}], "stream": False},
        )
        self.assertEqual(chat_res.status_code, 200)
        cdata = chat_res.json()
        self.assertEqual(cdata["usage"]["total_tokens"], 0)
        self.assertEqual(cdata["usage"]["remaining_tokens"], 0)
        self.assertEqual(cdata["tool_executions"][0]["connector_id"], "symon_suggest")

        # Organize drafts accurately across categories at 0 token cost
        org_bug = ca.post("/api/feedback/organize", json={"text": "/suggest Browser crashes when exporting huge tables"}).json()
        self.assertEqual(org_bug["draft"]["category"], "bug_report")
        org_feat = ca.post("/api/feedback/organize", json={"text": "/suggest Support exporting tables as CSV"}).json()
        self.assertEqual(org_feat["draft"]["category"], "feature_request")
        org_imp = ca.post("/api/feedback/organize", json={"text": "/suggest Improve contrast in mobile sidebar labels"}).json()
        self.assertEqual(org_imp["draft"]["category"], "improvement")

        # Submit WITHOUT consent -> server MUST strip conversation fields even if provided in payload
        sub1 = ca.post(
            "/api/feedback",
            json={
                "category": "feature_request",
                "title": "CSV export in usage history",
                "description": "Allow downloading billing ledger rows as CSV for bookkeeping.",
                "conversation_consent": False,
                "conversation_id": "conv_secret_123",
                "conversation_title": "Private Financial Chat",
                "conversation_excerpt": "Secret prompt context",
                "idempotency_key": "idem-sug-1",
            },
        )
        self.assertEqual(sub1.status_code, 200)
        fb1 = sub1.json()["feedback"]
        self.assertEqual(fb1["ticket_ref"], "SUG-0001")
        self.assertEqual(fb1["status"], "new")
        self.assertFalse(fb1["conversation_consent"])
        self.assertEqual(fb1["conversation_id"], "")
        self.assertEqual(fb1["conversation_title"], "")

        # Idempotent replay (same idempotency_key) does NOT create duplicate row
        sub1_replay = ca.post(
            "/api/feedback",
            json={
                "category": "feature_request",
                "title": "CSV export in usage history",
                "description": "Allow downloading billing ledger rows as CSV for bookkeeping.",
                "conversation_consent": False,
                "idempotency_key": "idem-sug-1",
            },
        )
        self.assertEqual(sub1_replay.status_code, 200)
        self.assertEqual(sub1_replay.json()["feedback"]["ticket_ref"], "SUG-0001")
        self.assertTrue(sub1_replay.json()["feedback"]["idempotent_replay"])

        # Content deduplication: matching content with different/no idempotency key -> 409
        sub_dup = ca.post(
            "/api/feedback",
            json={
                "category": "feature_request",
                "title": "  csv  export in usage history  ",
                "description": "Allow downloading billing ledger rows as CSV for bookkeeping.",
                "conversation_consent": False,
            },
        )
        self.assertEqual(sub_dup.status_code, 409)

        # Low-entropy spam blocked 400
        sub_spam = ca.post(
            "/api/feedback",
            json={
                "category": "general_feedback",
                "title": "aaaaaaaaaa",
                "description": "aaaaaaaaaaaaaaaaaaaa",
            },
        )
        self.assertEqual(sub_spam.status_code, 400)

        # Submit WITH explicit consent -> strips base64 images & preserves conversation ref
        sub2 = ca.post(
            "/api/feedback",
            json={
                "category": "bug_report",
                "title": "Table scroll on 320px screen",
                "description": "Wide 6-column tables should keep internal scroll inside wrapper.",
                "conversation_consent": True,
                "conversation_id": "conv_99",
                "conversation_title": "Mobile Layout Check",
                "conversation_excerpt": "User: test data:image/png;base64,AAAA1111==\n\nSymon: checked!",
            },
        )
        self.assertEqual(sub2.status_code, 200)
        fb2 = sub2.json()["feedback"]
        self.assertEqual(fb2["ticket_ref"], "SUG-0002")
        self.assertTrue(fb2["conversation_consent"])
        self.assertEqual(fb2["conversation_id"], "conv_99")

        # Burst rate limit (SYMON_FEEDBACK_BURST_MAX=3) -> 3rd succeeds, 4th returns 429
        sub3 = ca.post(
            "/api/feedback",
            json={
                "category": "improvement",
                "title": "Add keyboard shortcut hints",
                "description": "Show subtle Enter and Shift+Enter hint beneath the composer.",
            },
        )
        self.assertEqual(sub3.status_code, 200)
        sub4 = ca.post(
            "/api/feedback",
            json={
                "category": "general_feedback",
                "title": "Fourth rapid request",
                "description": "Testing spam protection rate limiter across bursts.",
            },
        )
        self.assertEqual(sub4.status_code, 429)
        self.assertIn("Retry-After", sub4.headers)

        # Wallet balance untouched at 0 throughout
        self.assertEqual(self.billing.get_balance(self.cust_a["id"], self.cust_a["email"]), 0)

        # RBAC: Customer B cannot see Customer A's feedback or access admin inbox
        cb = self._client(self.tok_b)
        self.assertEqual(cb.get("/api/feedback/mine").json()["items"], [])
        self.assertEqual(cb.get("/api/admin/feedback").status_code, 403)
        self.assertEqual(cb.patch(f"/api/admin/feedback/{fb1['id']}", json={"status": "resolved"}).status_code, 403)
        self.assertFalse(self.auth.check_route_access("/administration/feedback", self.cust_a)["allowed"])

        # Centralized Admin Inbox for Ben & Garrett: inspect consent gating, filter, triage status + note
        co = self._client(self.tok_owner)
        inbox = co.get("/api/admin/feedback").json()
        self.assertEqual(inbox["total"], 3)
        by_ref = {it["ticket_ref"]: it for it in inbox["items"]}
        self.assertEqual(by_ref["SUG-0001"]["conversation_excerpt"], "")
        self.assertEqual(by_ref["SUG-0001"]["conversation_title"], "")
        self.assertIn("[image omitted]", by_ref["SUG-0002"]["conversation_excerpt"])
        self.assertNotIn("AAAA1111==", by_ref["SUG-0002"]["conversation_excerpt"])

        # Admin triage update -> reflected in customer's /api/feedback/mine WITHOUT exposing admin_note
        patch_res = co.patch(
            f"/api/admin/feedback/{fb1['id']}",
            json={"status": "in_progress", "admin_note": "Scheduled by Garrett & Ben for release sprint"},
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(patch_res.json()["feedback"]["reviewed_by_email"], "owner-fb@example.test")

        mine_a = ca.get("/api/feedback/mine").json()["items"]
        mine_by_ref = {it["ticket_ref"]: it for it in mine_a}
        self.assertEqual(mine_by_ref["SUG-0001"]["status"], "in_progress")
        self.assertNotIn("admin_note", mine_by_ref["SUG-0001"])

        # Backup discovery includes symon_feedback.sqlite3
        self.assertIn(self.feedback_db.resolve(), discover_databases(self.tmp_dir))


class TestSuggestBrowserFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.chromium_bin = _find_chromium()
        if not cls.chromium_bin:
            raise unittest.SkipTest("Chromium not found")

        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="symon-suggest-browser-"))
        cls.dist_dir = cls.tmp_dir / "dist"
        cls.user_data = cls.tmp_dir / "chrome"
        cls.user_data.mkdir()

        built, _, msg = build_vite_bundle(REPO_ROOT, cls.dist_dir, timeout=60)
        if not built:
            shutil.rmtree(cls.tmp_dir, ignore_errors=True)
            raise unittest.SkipTest(msg)

        cls.auth_db = cls.tmp_dir / "auth.sqlite3"
        cls.billing_db = cls.tmp_dir / "billing.sqlite3"
        cls.feedback_db = cls.tmp_dir / "feedback.sqlite3"
        cls.auth = AuthAccessHook(cls.auth_db)
        cls.billing = BillingLedgerHook(cls.billing_db)
        cls.feedback = FeedbackInboxHook(cls.feedback_db)

        cls.owner = cls.auth.create_user("ben-owner@example.test", role="owner", password="OwnerPass!123")
        cls.customer = cls.auth.create_user("qa-suggest@example.test", role="customer", password="QaSuggest!123")
        cls.billing.get_wallet(cls.customer["id"], cls.customer["email"])

        cls.api_port = _free_port()
        cls.portal_port = _free_port()
        cls.cdp_port = _free_port()
        cls.api_base = f"http://127.0.0.1:{cls.api_port}"
        cls.portal_base = f"http://127.0.0.1:{cls.portal_port}"

        env = os.environ.copy()
        api_env = {
            **env,
            "API_PORT": str(cls.api_port),
            "SYMON_AUTOLOAD": "0",
            "SYMON_REQUIRE_AUTH": "1",
            "SYMON_AUTH_DB": str(cls.auth_db),
            "SYMON_BILLING_DB": str(cls.billing_db),
            "SYMON_FEEDBACK_DB": str(cls.feedback_db),
            "SYMON_STRIPE_ENV": str(cls.tmp_dir / "no_stripe.env"),
            "CUDA_VISIBLE_DEVICES": "",
            "PYTHONPATH": str(REPO_ROOT),
        }
        portal_env = {
            **env,
            "PORTAL_HOST": "127.0.0.1",
            "PORTAL_PORT": str(cls.portal_port),
            "PORTAL_API_UPSTREAM": cls.api_base,
            "PORTAL_MCP_UPSTREAM": "http://127.0.0.1:1",
            "PORTAL_WEB_DIST_DIR": str(cls.dist_dir),
            "SYMON_REQUIRE_AUTH": "1",
        }
        # Full FastAPI app via _stub_api_runner.py so chat status reports backend_ready=True cleanly without GPU
        cls.api_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "tests" / "_stub_api_runner.py")],
            cwd=str(REPO_ROOT),
            env=api_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.portal_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "portal" / "flask_app.py")],
            cwd=str(REPO_ROOT),
            env=portal_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        chrome_env = {k: v for k, v in env.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        cls.chrome_proc = subprocess.Popen(
            [
                cls.chromium_bin,
                "--headless",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-dbus",
                "--password-store=basic",
                "--use-mock-keychain",
                "--disable-dev-shm-usage",
                "--no-first-run",
                "--disable-extensions",
                "--disable-background-networking",
                f"--remote-debugging-port={cls.cdp_port}",
                f"--user-data-dir={cls.user_data}",
                "about:blank",
            ],
            env=chrome_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f"{cls.api_base}/health", timeout=1).read()
                urllib.request.urlopen(f"{cls.portal_base}/", timeout=1).read()
                urllib.request.urlopen(f"http://127.0.0.1:{cls.cdp_port}/json/version", timeout=1).read()
                return
            except Exception:
                time.sleep(0.15)
        cls.tearDownClass()
        raise RuntimeError("Failed to start temp server / Chromium for suggest browser test")

    @classmethod
    def tearDownClass(cls) -> None:
        for p in (getattr(cls, "chrome_proc", None), getattr(cls, "portal_proc", None), getattr(cls, "api_proc", None)):
            if p is not None:
                p.terminate()
                try:
                    p.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    p.kill()
        if hasattr(cls, "tmp_dir"):
            shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_end_to_end_discovery_confirmation_zero_tokens_and_admin_inbox(self) -> None:
        import websockets

        class CDP:
            def __init__(self, ws) -> None:
                self.ws = ws
                self.seq = 0
                self.pending = {}
                self._t = asyncio.create_task(self._read())

            async def _read(self) -> None:
                try:
                    async for raw in self.ws:
                        m = json.loads(raw)
                        if "id" in m:
                            fut = self.pending.pop(m["id"], None)
                            if fut and not fut.done():
                                fut.set_result(m)
                except Exception:
                    pass

            async def call(self, method: str, params: dict | None = None) -> dict:
                self.seq += 1
                cid = self.seq
                fut = asyncio.get_running_loop().create_future()
                self.pending[cid] = fut
                await self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                res = await asyncio.wait_for(fut, timeout=20)
                if "error" in res:
                    raise RuntimeError(res["error"])
                return res.get("result", {})

            async def eval(self, expr: str):
                res = await self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                if "exceptionDetails" in res:
                    raise RuntimeError(res["exceptionDetails"])
                return res.get("result", {}).get("value")

            async def wait_for(self, cond: str, timeout: float = 10.0) -> None:
                t0 = time.time()
                while time.time() - t0 < timeout:
                    if await self.eval(cond):
                        return
                    await asyncio.sleep(0.1)
                raise AssertionError(f"Timed out: {cond}")

            async def close(self) -> None:
                self._t.cancel()

        async def run() -> None:
            info = json.loads(
                urllib.request.urlopen(
                    urllib.request.Request(f"http://127.0.0.1:{self.cdp_port}/json/new?{self.portal_base}/symonchat/", method="PUT")
                ).read()
            )
            ws = await websockets.connect(info["webSocketDebuggerUrl"], max_size=8_000_000)
            cdp = CDP(ws)
            try:
                await cdp.call("Page.enable")
                await cdp.call("Runtime.enable")
                await cdp.call("Network.enable")
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                await cdp.wait_for("!!document.getElementById('sc-in-email')")

                # Sign in as 0-token customer
                await cdp.eval("""(() => {
                  const setVal = (el, v) => {
                    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.getElementById('sc-in-email'), 'qa-suggest@example.test');
                  setVal(document.getElementById('sc-in-pw'), 'QaSuggest!123');
                  document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("!!document.getElementById('sc-chat-view')")
                await asyncio.sleep(0.25)

                # 1. Sidebar Feedback option exists + Tools dialog lists symon_suggest
                self.assertTrue(await cdp.eval("!!document.getElementById('btn-toggle-feedback')"))
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.wait_for("!!document.getElementById('plus-start-suggest') && !!document.getElementById('plus-open-connectors')")
                await cdp.eval("document.getElementById('plus-open-connectors').click()")
                await cdp.wait_for("!!document.getElementById('sc-tools-tab-skills')")
                await cdp.eval("document.getElementById('sc-tools-tab-skills').click()")
                await cdp.wait_for("!!document.getElementById('btn-tools-start-suggest')")
                await cdp.eval("document.getElementById('sc-tools-close').click()")

                # 2. Slash autocomplete pops when typing '/sug' & completes on click
                await cdp.eval("""(() => {
                  const ta = document.getElementById('sc-input');
                  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(ta, '/sug');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await cdp.wait_for("!!document.querySelector('#sc-slash-menu [data-slash-cmd=\"/suggest\"]')")
                await cdp.eval("""(() => {
                  const btn = document.querySelector('#sc-slash-menu [data-slash-cmd="/suggest"]');
                  btn.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
                })()""")
                await cdp.wait_for("document.getElementById('sc-input').value === '/suggest '")

                # 3. Send '/suggest Add keyboard shortcut hints' at 0 balance -> organizes confirmation card without opening billing modal!
                await cdp.eval("""(() => {
                  const ta = document.getElementById('sc-input');
                  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(ta, '/suggest Add keyboard shortcut hints under composer');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await cdp.eval("document.getElementById('btn-sc-send').click()")
                await cdp.wait_for("!!document.querySelector('[data-suggest-mode=\"confirm\"]')")
                self.assertEqual(await cdp.eval("document.querySelectorAll('.suggest-card').length"), 0)
                self.assertFalse(await cdp.eval("document.getElementById('modal-packs').classList.contains('open')"))

                # Test conversational confirmation -> submit SUG-0001 (0 tokens)
                if os.environ.get("SYMON_SAVE_SUGGEST_SCREENSHOTS") == "1":
                    import base64
                    sd = Path("/home/google/.gemini/antigravity/brain/4b561466-5121-45db-a21b-470307ccc870/scratch")
                    sd.mkdir(parents=True, exist_ok=True)
                    snap_c = await cdp.call("Page.captureScreenshot", {"format": "png"})
                    (sd / "08_suggest_confirm_desktop.png").write_bytes(base64.b64decode(snap_c["data"]))

                # 4. Confirm conversationally -> ticket SUG-0001 receipt rendered & balance still 0 tok
                await cdp.eval("""(() => {
                  const ta = document.getElementById('sc-input');
                  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(ta, 'confirm');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await cdp.eval("document.getElementById('btn-sc-send').click()")
                await cdp.wait_for("!!document.querySelector('[data-suggest-ticket=\"SUG-0001\"]')")
                self.assertEqual(await cdp.eval("document.querySelectorAll('.suggest-card').length"), 0)
                self.assertEqual(await cdp.eval("document.getElementById('sc-balance-pill')?.textContent?.trim()"), "0 tok")
                self.assertEqual(self.billing.get_balance(self.customer["id"], self.customer["email"]), 0)

                if os.environ.get("SYMON_SAVE_SUGGEST_SCREENSHOTS") == "1":
                    import base64
                    sd = Path("/home/google/.gemini/antigravity/brain/4b561466-5121-45db-a21b-470307ccc870/scratch")
                    snap_r = await cdp.call("Page.captureScreenshot", {"format": "png"})
                    (sd / "09_suggest_submitted_desktop.png").write_bytes(base64.b64decode(snap_r["data"]))

                # Also verify sidebar Feedback button opens interactive prompt & can be cancelled cleanly
                await cdp.eval("document.getElementById('btn-toggle-feedback').click()")
                await cdp.wait_for("!!document.querySelector('[data-suggest-mode=\"prompt\"]')")
                await cdp.eval("""(() => {
                  const ta = document.getElementById('sc-input');
                  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(ta, 'cancel');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await cdp.eval("document.getElementById('btn-sc-send').click()")
                await cdp.wait_for("!!document.querySelector('[data-suggest-mode=\"cancelled\"]')")
                self.assertEqual(await cdp.eval("document.querySelectorAll('[data-suggest-mode=\"prompt\"]').length"), 0)

                # Verify every /suggest user & assistant turn in localStorage carries suggestTurn=true
                stored_turns = await cdp.eval("""(() => {
                  const stored = JSON.parse(localStorage.getItem('symonchat_convs_v2_qa-suggest@example.test') || '[]');
                  return (stored[0]?.messages || []).map((m) => ({
                    role: m.role,
                    suggestTurn: !!m.suggestTurn,
                    mode: m.suggestState?.mode || '',
                  }));
                })()""")
                self.assertTrue(len(stored_turns) >= 4, f"Expected suggest turns in history, got {stored_turns}")
                self.assertTrue(
                    all(t["suggestTurn"] for t in stored_turns),
                    f"Every /suggest user & assistant turn must have suggestTurn=true: {stored_turns}",
                )

                # Grant customer tokens in temp DB, reload the same thread, and prove a normal chat turn
                # sends ONLY the new user message with ZERO leaked /suggest messages in req.messages
                self.billing.credit_tokens(
                    user_id=self.customer["id"],
                    email=self.customer["email"],
                    tokens=1000,
                    note="test-credit",
                )
                await cdp.call("Page.reload")
                await cdp.wait_for("!!document.getElementById('sc-chat-view') && document.getElementById('sc-balance-pill')?.textContent?.trim() === '1,000 tok'")
                await cdp.eval("""(() => {
                  window.__capturedChatBody = null;
                  const origFetch = window.fetch.bind(window);
                  window.fetch = (url, opts) => {
                    if (typeof url === 'string' && url.includes('/v1/chat/completions') && opts && opts.body) {
                      window.__capturedChatBody = JSON.parse(opts.body);
                      return Promise.resolve(new Response('data: [DONE]\\n\\n', { status: 200, headers: { 'Content-Type': 'text/event-stream' } }));
                    }
                    return origFetch(url, opts);
                  };
                  const ta = document.getElementById('sc-input');
                  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(ta, 'Explain compilation technique');
                  ta.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await cdp.eval("document.getElementById('btn-sc-send').click()")
                await cdp.wait_for("!!window.__capturedChatBody")
                captured_msgs = await cdp.eval("window.__capturedChatBody.messages")
                self.assertEqual(
                    captured_msgs,
                    [{"role": "user", "content": "Explain compilation technique"}],
                    f"/suggest turns leaked into model prompt history: {captured_msgs}",
                )

                # 5. Customer denied /administration/feedback/
                await cdp.call("Network.clearBrowserCookies")
                await cdp.call("Page.navigate", {"url": f"{self.portal_base}/administration/feedback/"})
                await cdp.wait_for("!!document.querySelector('form input[name=\"email\"]')")

                # 6. Admin signs in and manages centralized feedback inbox + status update cleanly
                await cdp.eval("""(() => {
                  const setVal = (el, v) => {
                    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.querySelector('input[name="email"]'), 'ben-owner@example.test');
                  setVal(document.querySelector('input[name="password"]'), 'OwnerPass!123');
                  document.querySelector('form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("!!document.querySelector('[data-feedback-ref=\"SUG-0001\"]')")
                ov = await cdp.eval("document.documentElement.scrollWidth - window.innerWidth")
                self.assertLessEqual(ov, 0)
                await cdp.eval("""(() => {
                  const row = document.querySelector('[data-feedback-ref="SUG-0001"]');
                  const sel = row.querySelector('select');
                  sel.value = 'triaged';
                  sel.dispatchEvent(new Event('change', { bubbles: true }));
                  row.querySelector('button.btn-primary').click();
                })()""")
                await cdp.wait_for("document.body.textContent.includes('Saved SUG-0001 (Triaged)')")
                if os.environ.get("SYMON_SAVE_SUGGEST_SCREENSHOTS") == "1":
                    import base64
                    sd = Path("/home/google/.gemini/antigravity/brain/4b561466-5121-45db-a21b-470307ccc870/scratch")
                    snap_a = await cdp.call("Page.captureScreenshot", {"format": "png"})
                    (sd / "10_admin_feedback_inbox.png").write_bytes(base64.b64decode(snap_a["data"]))
            finally:
                await cdp.close()
                await ws.close()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
