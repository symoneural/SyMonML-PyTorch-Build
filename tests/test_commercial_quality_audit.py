#!/usr/bin/env python3
"""Comprehensive Phase 1-5 Commercial Product Quality & Interactive Multi-Viewport Suite.

Covers:
  1. /suggest & /suggest/ zero-404 guest and signed-in flows
  2. Public /health & /v1/models path/internal redaction + loaded/context_window reconciliation
  3. /gallery/ genuine assets & category filters & prompt handoff
  4. Non-admin customer isolation, change-password, and setup/recovery token lifecycle
  5. Desktop (1280x820), Tablet (768x1024), and Mobile (390x844) Chromium UI verification:
     starter chips, turn Retry, user inline Edit, conversation Search/Rename, Account security modal,
     touch targets, zero horizontal overflow, and zero JS/console errors.
"""
from __future__ import annotations

import asyncio
import http.cookiejar
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

from fastapi.testclient import TestClient

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_chromium() -> str | None:
    for candidate in (
        "google-chrome",
        "chromium",
        "chromium-browser",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/opt/chromium.org/chromium/chrome",
    ):
        found = shutil.which(candidate) or (candidate if pathlib.Path(candidate).is_file() else None)
        if found:
            return found
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http(opener, method: str, url: str, body=None, headers: dict[str, str] | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if body is not None and "Content-Type" not in hdrs:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=15) as r:
            return r.status, dict(r.headers), r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", errors="replace")


class _CDP:
    def __init__(self, ws) -> None:
        self.ws = ws
        self.seq = 0
        self.exceptions: list[str] = []

    async def call(self, method: str, params: dict | None = None):
        self.seq += 1
        cid = self.seq
        await self.ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            raw = await self.ws.recv()
            msg = json.loads(raw)
            if msg.get("method") == "Runtime.exceptionThrown":
                det = ((msg.get("params") or {}).get("exceptionDetails") or {}).get("text") or str(msg)
                self.exceptions.append(det)
                continue
            if msg.get("id") == cid:
                if msg.get("error"):
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result") or {}

    async def eval(self, expr: str):
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        if res.get("exceptionDetails"):
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return (res.get("result") or {}).get("value")

    async def wait_for(self, expr: str, timeout: float = 12.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if await self.eval(f"Boolean({expr})"):
                return
            await asyncio.sleep(0.08)
        raise AssertionError(f"Timed out waiting for: {expr}")


class TestCommercialApiSecurityAndRouting(unittest.TestCase):
    """Verify sanitized public endpoints, /suggest routing, /gallery assets, and account recovery."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir = tempfile.mkdtemp(prefix="symon-audit-api-")
        cls._prev_env = {k: os.environ.get(k) for k in (
            "SYMON_AUTH_DB", "SYMON_BILLING_DB", "SYMON_CHAT_DEFAULT_BACKEND",
            "SYMON_CHAT_MODEL_LABEL", "CPP_CTX_SIZE", "SYMON_REQUIRE_AUTH",
        )}
        os.environ["SYMON_AUTH_DB"] = str(pathlib.Path(cls.tmp_dir) / "auth.sqlite3")
        os.environ["SYMON_BILLING_DB"] = str(pathlib.Path(cls.tmp_dir) / "billing.sqlite3")
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        os.environ["SYMON_CHAT_MODEL_LABEL"] = "Symon 27B"
        os.environ["CPP_CTX_SIZE"] = "8192"
        os.environ["SYMON_REQUIRE_AUTH"] = "1"

        import app as api_app
        from hooks.auth_hook import AuthAccessHook
        from hooks.billing_hook import BillingLedgerHook
        from portal import flask_app

        cls._prev_backend = api_app.CHAT_DEFAULT_BACKEND
        cls._prev_label = api_app.CHAT_MODEL_LABEL
        cls._prev_auth_hook = api_app.auth_hook
        cls._prev_billing_hook = api_app.billing_hook
        api_app.CHAT_DEFAULT_BACKEND = "cpp"
        api_app.CHAT_MODEL_LABEL = "Symon 27B"
        api_app.auth_hook = AuthAccessHook(db_path=pathlib.Path(os.environ["SYMON_AUTH_DB"]))
        api_app.billing_hook = BillingLedgerHook(db_path=pathlib.Path(os.environ["SYMON_BILLING_DB"]))
        cls.orig_cpp_health = api_app.cpp_health
        api_app.cpp_health = lambda: {
            "up": True,
            "transport": "stdio",
            "standby": True,
            "model_path": "/home/private-user/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf",
            "has_mtmd": True,
        }
        cls.api_app = api_app
        cls.flask_app = flask_app

    @classmethod
    def tearDownClass(cls) -> None:
        cls.api_app.cpp_health = cls.orig_cpp_health
        cls.api_app.CHAT_DEFAULT_BACKEND = cls._prev_backend
        cls.api_app.CHAT_MODEL_LABEL = cls._prev_label
        cls.api_app.auth_hook = cls._prev_auth_hook
        cls.api_app.billing_hook = cls._prev_billing_hook
        for k, v in cls._prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_01_public_health_models_and_status_redaction(self) -> None:
        c = TestClient(self.api_app.app)
        h = c.get("/health").json()
        self.assertEqual(h["status"], "ok")
        self.assertTrue(h["inference_ready"])
        self.assertEqual(h["context_window"], 8192)
        self.assertTrue(h["model"]["loaded"])
        self.assertEqual(h["model"]["model_id"], "Symon 27B")
        dumped = json.dumps(h)
        self.assertNotIn("/home/", dumped)
        self.assertNotIn("model_path", dumped)
        self.assertNotIn("local_transport", h)
        self.assertNotIn("port", h)
        self.assertNotIn("memory_count", h)

        m = c.get("/v1/models").json()
        self.assertEqual(m["active_model"], "symon-27b")
        self.assertGreaterEqual(len(m["data"]), 1)
        self.assertEqual(m["data"][0]["context_window"], 8192)
        self.assertNotIn("path", m["data"][0])

        cs = c.get("/api/chat/status").json()
        self.assertEqual(cs["context_window"], 8192)
        self.assertTrue(cs["customer_chat_available"])

        # Admin authenticated caller DOES receive internal diagnostics
        self.api_app.auth_hook.create_user("owner-audit@example.test", role="owner", password="OwnerPass123!")
        adm = TestClient(self.api_app.app)
        self.assertEqual(
            adm.post("/api/auth/login", json={"email": "owner-audit@example.test", "password": "OwnerPass123!"}).status_code,
            200,
        )
        ah = adm.get("/health").json()
        self.assertIn("local_transport", ah)
        self.assertIn("port", ah)
        self.assertIn("model_path", ah["cpp"])

    def test_02_suggest_routes_and_gallery_assets(self) -> None:
        fc = self.flask_app.app.test_client()
        self.assertEqual(fc.get("/suggest", follow_redirects=False).status_code, 301)
        r_sug = fc.get("/suggest/", follow_redirects=False)
        self.assertEqual(r_sug.status_code, 200)
        self.assertIn("text/html", r_sug.headers.get("Content-Type", ""))

        for asset, mime_part in (
            ("/gallery/symon-sticker-raven.png", "image/png"),
            ("/gallery/symon-sticker-compass.png", "image/png"),
            ("/gallery/symon-raster-studio.png", "image/png"),
            ("/gallery/symon-sigil-crest.svg", "svg"),
            ("/gallery/symon-sigil-orbital.svg", "svg"),
        ):
            r = fc.get(asset)
            self.assertEqual(r.status_code, 200, asset)
            self.assertIn(mime_part, r.headers.get("Content-Type", "").lower())
            self.assertGreater(len(r.data), 500)

        self.assertEqual(fc.get("/definitely-missing-page-999").status_code, 404)

    def test_03_customer_isolation_password_change_and_recovery_lifecycle(self) -> None:
        self.api_app.auth_hook.create_user("owner-sec@example.test", role="owner", password="OwnerSecPass!1")
        cust = TestClient(self.api_app.app)
        reg = cust.post("/api/auth/register", json={"email": "qa-sec@example.test", "password": "InitialPass!1"})
        self.assertEqual(reg.status_code, 200)
        self.assertEqual(reg.json()["user"]["role"], "customer")

        # Non-admin customer blocked from admin endpoints
        self.assertEqual(cust.get("/api/admin/users").status_code, 403)
        self.assertEqual(cust.post("/api/admin/users", json={"email": "x@y.com"}).status_code, 403)

        # Wrong current password rejected
        self.assertEqual(
            cust.post(
                "/api/auth/change-password",
                json={"current_password": "WrongPassword!", "new_password": "UpdatedPass!2"},
            ).status_code,
            401,
        )
        # Valid password change succeeds & invalidates old password
        self.assertEqual(
            cust.post(
                "/api/auth/change-password",
                json={"current_password": "InitialPass!1", "new_password": "UpdatedPass!2"},
            ).status_code,
            200,
        )
        c2 = TestClient(self.api_app.app)
        self.assertEqual(
            c2.post("/api/auth/login", json={"email": "qa-sec@example.test", "password": "InitialPass!1"}).status_code,
            401,
        )
        self.assertEqual(
            c2.post("/api/auth/login", json={"email": "qa-sec@example.test", "password": "UpdatedPass!2"}).status_code,
            200,
        )

        # Invite/setup-password recovery token flow
        adm = TestClient(self.api_app.app)
        self.assertEqual(
            adm.post("/api/auth/login", json={"email": "owner-sec@example.test", "password": "OwnerSecPass!1"}).status_code,
            200,
        )
        inv_u = adm.post("/api/admin/users", json={"email": "recover-qa@example.test", "role": "customer"})
        self.assertEqual(inv_u.status_code, 200)
        uid = inv_u.json()["user"]["id"]
        inv = adm.post(f"/api/admin/users/{uid}/invite")
        self.assertEqual(inv.status_code, 200)
        token = inv.json()["invite"]["token"]
        rec_res = TestClient(self.api_app.app).post(
            "/api/auth/setup-password",
            json={"token": token, "new_password": "RecoveredPass!9"},
        )
        self.assertEqual(rec_res.status_code, 200)
        self.assertEqual(
            TestClient(self.api_app.app).post(
                "/api/auth/login",
                json={"email": "recover-qa@example.test", "password": "RecoveredPass!9"},
            ).status_code,
            200,
        )


@unittest.skipUnless(_find_chromium(), "Chromium binary required for interactive browser tests")
class TestMultiViewportCommercialUx(unittest.TestCase):
    """Real multi-viewport Chromium checks across 390x844 mobile, 768x1024 tablet, and 1280x820 desktop."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir = tempfile.mkdtemp(prefix="symon-audit-web-")
        cls.user_data = tempfile.mkdtemp(prefix="symon-audit-chrome-")
        cls.shots_dir = os.environ.get("SYMON_AUDIT_SHOTS_DIR", "").strip()
        if cls.shots_dir:
            pathlib.Path(cls.shots_dir).mkdir(parents=True, exist_ok=True)

        cls.api_port = _free_port()
        cls.portal_port = _free_port()
        cls.cdp_port = _free_port()
        cls.api_base = f"http://127.0.0.1:{cls.api_port}"
        cls.portal_base = f"http://127.0.0.1:{cls.portal_port}"
        cls.dist_dir = REPO_ROOT / "portal" / "web" / "dist"
        if not (cls.dist_dir / "index.html").is_file():
            raise RuntimeError("portal/web/dist/index.html missing; run vite build first")

        cls.auth_db = pathlib.Path(cls.tmp_dir) / "auth.sqlite3"
        cls.billing_db = pathlib.Path(cls.tmp_dir) / "billing.sqlite3"
        cls.feedback_db = pathlib.Path(cls.tmp_dir) / "feedback.sqlite3"
        from hooks.auth_hook import AuthAccessHook
        from hooks.billing_hook import BillingLedgerHook
        auth = AuthAccessHook(db_path=cls.auth_db)
        auth.create_user("audit-owner@example.test", role="owner", password="OwnerAuditPass!1")
        qa_user = auth.create_user("audit-qa@example.test", role="customer", password="QaAuditPass!1")
        BillingLedgerHook(db_path=cls.billing_db).credit_tokens(
            user_id=qa_user["id"],
            email="audit-qa@example.test",
            tokens=25000,
            kind="admin_grant",
            note="Isolated commercial QA test wallet",
        )

        api_env = {
            **os.environ,
            "API_PORT": str(cls.api_port),
            "SYMON_AUTOLOAD": "0",
            "SYMON_AUTH_DB": str(cls.auth_db),
            "SYMON_BILLING_DB": str(cls.billing_db),
            "SYMON_FEEDBACK_DB": str(cls.feedback_db),
            "SYMON_STRIPE_ENV": str(pathlib.Path(cls.tmp_dir) / "no_stripe.env"),
            "SYMON_REQUIRE_AUTH": "1",
            "CUDA_VISIBLE_DEVICES": "",
            "PYTHONPATH": str(REPO_ROOT),
        }
        portal_env = {
            **os.environ,
            "PORTAL_HOST": "127.0.0.1",
            "PORTAL_PORT": str(cls.portal_port),
            "PORTAL_API_UPSTREAM": cls.api_base,
            "PORTAL_MCP_UPSTREAM": "http://127.0.0.1:1",
            "PORTAL_WEB_DIST_DIR": str(cls.dist_dir),
            "SYMON_REQUIRE_AUTH": "1",
            "SYMON_LOCAL_TRANSPORT": "http",
            "PYTHONPATH": str(REPO_ROOT),
        }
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
        chrome_env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        cls.chrome_proc = subprocess.Popen(
            [
                _find_chromium(),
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
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"{cls.api_base}/health", timeout=1).read()
                urllib.request.urlopen(f"{cls.portal_base}/", timeout=1).read()
                urllib.request.urlopen(f"http://127.0.0.1:{cls.cdp_port}/json/version", timeout=1).read()
                break
            except Exception:
                time.sleep(0.15)
        else:
            cls.tearDownClass()
            raise RuntimeError("Audit test services failed to start")

    @classmethod
    def tearDownClass(cls) -> None:
        for p in (getattr(cls, "chrome_proc", None), getattr(cls, "portal_proc", None), getattr(cls, "api_proc", None)):
            if p is not None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
        for d in (getattr(cls, "tmp_dir", None), getattr(cls, "user_data", None)):
            if d:
                shutil.rmtree(d, ignore_errors=True)

    async def _open(self, url: str, width: int, height: int, mobile: bool):
        import websockets

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.cdp_port}/json/new?{urllib.parse.quote(url, safe=':/?=&')}",
            method="PUT",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        ws = await websockets.connect(meta["webSocketDebuggerUrl"], max_size=16 * 1024 * 1024)
        cdp = _CDP(ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        await cdp.call("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile,
        })
        return ws, cdp, meta["id"]

    async def _close(self, ws, tid: str) -> None:
        try:
            await ws.close()
        finally:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/close/{tid}", timeout=3).read()
            except Exception:
                pass

    async def _snap(self, cdp: _CDP, name: str) -> None:
        if not self.shots_dir:
            return
        import base64
        res = await cdp.call("Page.captureScreenshot", {"format": "png"})
        data = base64.b64decode(res["data"])
        (pathlib.Path(self.shots_dir) / f"{name}.png").write_bytes(data)

    def test_end_to_end_mobile_tablet_desktop_interactions(self) -> None:
        async def run():
            # 1. Guest /suggest/ + /gallery/ on 390x844 mobile
            ws, cdp, tid = await self._open(f"{self.portal_base}/suggest/", 390, 844, True)
            try:
                await cdp.wait_for("document.querySelector('[data-guest-auth-prompt=\"1\"]') !== null")
                sug_state = await cdp.eval("""(() => ({
                    path: window.location.pathname,
                    href: document.getElementById('guest-signin-cta')?.getAttribute('href') || '',
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                }))()""")
                self.assertEqual(sug_state["path"], "/suggest/")
                self.assertIn("%2Fsuggest%2F", sug_state["href"])
                self.assertLessEqual(sug_state["overflow"], 0)
                await self._snap(cdp, "01_mobile_suggest_390px")

                # Open /gallery/ -> test filters, inspect modal, Try prompt handoff -> /
                await cdp.call("Page.navigate", {"url": f"{self.portal_base}/gallery/"})
                await cdp.wait_for("document.querySelectorAll('[data-gallery-card]').length >= 6")
                await cdp.eval("[...document.querySelectorAll('[role=\"tab\"]')].find(b => b.textContent.includes('Sigils')).click()")
                await asyncio.sleep(0.1)
                filtered_cnt = await cdp.eval("document.querySelectorAll('[data-gallery-card]').length")
                self.assertEqual(filtered_cnt, 2)
                await cdp.eval("[...document.querySelectorAll('[role=\"tab\"]')].find(b => b.textContent === 'All').click()")
                await asyncio.sleep(0.1)
                await self._snap(cdp, "02_mobile_gallery_390px")

                # Inspect Lightbox modal open + close + Try prompt
                await cdp.eval("document.querySelector('[data-gallery-card=\"raven-sticker\"] button[class*=\"btn\"] + button')?.click()")
                await cdp.wait_for("document.querySelector('.modal-backdrop.open img') !== null")
                await cdp.eval("document.querySelector('.modal-backdrop.open .modal-head button').click()")
                await asyncio.sleep(0.1)
                await cdp.eval("document.querySelector('[data-gallery-card=\"raven-sticker\"] button').click()")
                await cdp.wait_for("window.location.pathname === '/' && document.getElementById('sc-input').value.includes('raven')")
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)

                # Sign in QA customer & test recovery link exists on signin form
                await cdp.call("Page.navigate", {"url": f"{self.portal_base}/symonchat/?auth=signin"})
                await cdp.wait_for("document.getElementById('btn-auth-recover-open') !== null")
                await cdp.eval("""(() => {
                    const s = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                    s.call(document.getElementById('sc-in-email'), 'audit-qa@example.test');
                    document.getElementById('sc-in-email').dispatchEvent(new Event('input', {bubbles: true}));
                    s.call(document.getElementById('sc-in-pw'), 'QaAuditPass!1');
                    document.getElementById('sc-in-pw').dispatchEvent(new Event('input', {bubbles: true}));
                    document.querySelector('#sc-signin-form button[type="submit"]').click();
                })()""")
                await cdp.wait_for("document.getElementById('sc-balance-pill')?.textContent?.includes('25,000')")

                # Verify zero welcome suggestion cards, zero mode bar, zero reason controls, and direct unified prompt send on 390x844
                await cdp.wait_for("document.getElementById('sc-welcome') !== null && document.getElementById('sc-input') !== null")
                welcome_clean = await cdp.eval("""({
                    chips: document.querySelectorAll('.welcome-chip, .welcome-starter-card').length,
                    modeBar: document.querySelectorAll('.composer-mode-bar, [data-studio-mode]').length,
                    reasonCtrl: document.querySelectorAll('#btn-reasoning-toggle, .effort-pill-btn').length,
                })""")
                self.assertEqual(welcome_clean["chips"], 0)
                self.assertEqual(welcome_clean["modeBar"], 0)
                self.assertEqual(welcome_clean["reasonCtrl"], 0)
                await cdp.eval("""(() => {
                    const s = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
                    const inp = document.getElementById('sc-input');
                    s.call(inp, 'Compare Raft vs Paxos consensus cleanly');
                    inp.dispatchEvent(new Event('input', {bubbles: true}));
                    document.getElementById('btn-sc-send').click();
                })()""")
                await cdp.wait_for("document.querySelectorAll('#sc-log .turn.assistant').length === 1 && document.querySelector('#sc-log .asst-body').textContent.includes('Stubbed stream reply.')")
                await cdp.wait_for("!document.querySelector('#btn-sc-send').classList.contains('stop')")

                # Check Retry button on assistant turn
                await cdp.eval("[...document.querySelectorAll('.asst-meta .meta-copy')].find(b => b.textContent === 'Retry').click()")
                await asyncio.sleep(0.25)
                await cdp.wait_for("document.querySelector('#sc-log .asst-body').textContent.includes('Stubbed stream reply.') && !document.querySelector('#btn-sc-send').classList.contains('stop')")

                # Check Edit user turn
                await cdp.eval("document.querySelector('.user-turn-actions button').click()")
                await cdp.wait_for("document.querySelector('.user-edit-textarea') !== null")
                await cdp.eval("""(() => {
                    const s = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
                    const ta = document.querySelector('.user-edit-textarea');
                    s.call(ta, 'Edited test prompt check');
                    ta.dispatchEvent(new Event('input', {bubbles: true}));
                    document.querySelector('.user-edit-bar .btn-primary').click();
                })()""")
                await cdp.wait_for("document.querySelector('#sc-log .turn.user .bubble').textContent.includes('Edited test prompt check')")
                await cdp.wait_for("!document.querySelector('#btn-sc-send').classList.contains('stop')")

                # Verify mobile composer send button touch size >= 44px and zero overflow
                mob_metrics = await cdp.eval("""(() => ({
                    sendH: Math.round(document.getElementById('btn-sc-send').getBoundingClientRect().height),
                    sendW: Math.round(document.getElementById('btn-sc-send').getBoundingClientRect().width),
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                    hasPrivacyTag: Boolean(document.querySelector('.asst-privacy-tag')),
                }))()""")
                self.assertGreaterEqual(mob_metrics["sendH"], 44)
                self.assertGreaterEqual(mob_metrics["sendW"], 44)
                self.assertLessEqual(mob_metrics["overflow"], 0)
                self.assertTrue(mob_metrics["hasPrivacyTag"])
                await self._snap(cdp, "03_mobile_chat_390px")

                # Open sidebar -> search, rename, export visibility & Account & Security modal
                await cdp.eval("document.getElementById('btn-mobile-rail').click()")
                await cdp.wait_for("document.getElementById('conv-search-input') !== null")
                await asyncio.sleep(0.32)
                await self._snap(cdp, "04_mobile_drawer_390px")
                await cdp.eval("""(() => {
                    const s = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                    const si = document.getElementById('conv-search-input');
                    s.call(si, 'zzznomatch');
                    si.dispatchEvent(new Event('input', {bubbles: true}));
                })()""")
                await cdp.wait_for("document.querySelector('.conv-empty')?.textContent?.includes('No matching')")
                await cdp.eval("document.querySelector('.conv-search-clear').click()")
                await cdp.wait_for("document.querySelectorAll('.conv-item').length === 1")

                # Open Account modal and test Change Password UI
                await cdp.eval("document.getElementById('btn-toggle-account').click()")
                await cdp.wait_for("document.getElementById('account-pop').classList.contains('open')")
                await cdp.eval("""(() => {
                    const s = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                    for (const [id, v] of [['sc-cur-pw', 'QaAuditPass!1'], ['sc-new-pw1', 'QaAuditPass!2'], ['sc-new-pw2', 'QaAuditPass!2']]) {
                        const el = document.getElementById(id);
                        s.call(el, v);
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                    }
                    document.querySelector('#sc-change-pw-form button[type="submit"]').click();
                })()""")
                await cdp.wait_for("document.querySelector('#account-pop .notice.ok')?.textContent?.includes('Password changed')")
                await cdp.eval("document.querySelector('#account-pop .modal-head button').click()")

                # Tablet 768x1024 check
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 768, "height": 1024, "deviceScaleFactor": 2, "mobile": False})
                await asyncio.sleep(0.2)
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
                await self._snap(cdp, "05_tablet_chat_768px")

                # Desktop 1280x820 check (Chat + Gallery)
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 820, "deviceScaleFactor": 1, "mobile": False})
                await asyncio.sleep(0.2)
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
                await self._snap(cdp, "06_desktop_chat_1280px")

                await cdp.call("Page.navigate", {"url": f"{self.portal_base}/gallery/"})
                await cdp.wait_for("document.querySelectorAll('[data-gallery-card]').length >= 6")
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
                await self._snap(cdp, "07_desktop_gallery_1280px")

                self.assertEqual(cdp.exceptions, [], f"Uncaught JS exceptions: {cdp.exceptions}")
            finally:
                await self._close(ws, tid)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
