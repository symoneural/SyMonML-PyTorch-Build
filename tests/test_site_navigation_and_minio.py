#!/usr/bin/env python3
"""End-to-end verification of SymonStack site navigation, role boundaries,
sign-in return (?next=), 404 handling, Learn (/learn/), and read-only MinIO
checkpoint browser (/administration/minio/) across desktop and iPhone viewports.

Safety guarantees:
  - Runs against disposable temp SQLite auth/billing/memory DBs and a disposable
    temp Vite build (PORTAL_WEB_DIST_DIR) so live portal/web/dist/ and live
    services are NEVER modified or restarted.
  - Uses tests/_stub_api_runner.py (zero GPU, zero live model, zero Stripe).
  - Browser tests run in Linux Headless Chromium (emulating 320px/390px iPhone
    and 1280px desktop; NOT real iOS Safari).
"""
from __future__ import annotations

import asyncio
import http.cookiejar
import json
import os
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
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from hooks.auth_hook import AuthAccessHook  # noqa: E402
from hooks.billing_hook import BillingLedgerHook  # noqa: E402


def _find_chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http(opener, method: str, url: str, payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "ignore")
            return resp.status, dict(resp.headers), raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "ignore")
        return exc.code, dict(exc.headers), raw


class _CDP:
    def __init__(self, ws) -> None:
        self.ws = ws
        self.seq = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.events: list[dict] = []
        self._reader_task = asyncio.create_task(self._reader())

    async def _reader(self) -> None:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self.pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        fut.set_result(msg)
                else:
                    self.events.append(msg)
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
            raise RuntimeError(f"CDP {method} error: {res['error']}")
        return res.get("result", {})

    async def eval(self, expr: str):
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def wait_for(self, js_cond: str, timeout: float = 8.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if await self.eval(js_cond):
                return
            await asyncio.sleep(0.1)
        raise AssertionError(f"Timed out waiting for JS condition: {js_cond}")

    async def close(self) -> None:
        self._reader_task.cancel()


class SiteNavigationAndMinioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="symon-nav-test-"))
        cls.user_data = Path(tempfile.mkdtemp(prefix="symon-nav-chrome-"))
        cls.dist_dir = cls.tmp_dir / "dist"
        cls.auth_db = cls.tmp_dir / "auth.sqlite3"
        cls.billing_db = cls.tmp_dir / "billing.sqlite3"
        cls.memory_db = cls.tmp_dir / "memory.sqlite3"
        cls.training_tmp = cls.tmp_dir / "training"
        cls.training_tmp.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "training" / "registry.json", cls.training_tmp / "registry.json")

        # Build current React bundle into disposable temp dir (live portal/web/dist untouched)
        vite_bin = REPO_ROOT / "portal" / "web" / "node_modules" / ".bin" / "vite"
        if not vite_bin.is_file():
            cls.tearDownClass()
            raise unittest.SkipTest("Vite binary missing under portal/web/node_modules/.bin/vite")
        build = subprocess.run(
            [str(vite_bin), "build", str(REPO_ROOT / "portal" / "web"), "--outDir", str(cls.dist_dir), "--emptyOutDir"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if build.returncode != 0:
            cls.tearDownClass()
            raise RuntimeError(f"Vite build failed:\n{build.stdout}\n{build.stderr}")

        # Seed accounts & fixture custom route
        cls.auth = AuthAccessHook(cls.auth_db)
        cls.billing = BillingLedgerHook(cls.billing_db)

        cls.owner = cls.auth.create_user("nav-owner@example.test", role="owner", password="NavOwnerPass!123")
        cls.admin_user = cls.auth.create_user("nav-admin@example.test", role="admin", password="NavAdminPass!123")
        cls.customer = cls.auth.create_user("nav-customer@example.test", role="customer", password="NavCustomerPass!123")
        cls.billing.credit_tokens(
            user_id=cls.customer["id"],
            email=cls.customer["email"],
            tokens=20,
            kind="admin_grant",
            note="nav-wallet-fixture",
        )
        cls.member = cls.auth.create_user("nav-member@example.test", role="member", password="NavMemberPass!123")
        cls.r_custom = cls.auth.create_route(slug="/qa-member-lab", name="Member Lab", is_public=False)
        cls.auth.apply_user_route_access(
            cls.member["id"],
            [{"route_id": cls.r_custom["id"], "allowed": True, "expected_allowed": False}],
        )

        cls.api_port = _free_port()
        cls.flask_port = _free_port()
        cls.api_base = f"http://127.0.0.1:{cls.api_port}"
        cls.site_base = f"http://127.0.0.1:{cls.flask_port}"

        api_env = os.environ.copy()
        api_env.update(
            API_PORT=str(cls.api_port),
            SYMON_AUTOLOAD="0",
            SYMON_REQUIRE_AUTH="1",
            SYMON_AUTH_DB=str(cls.auth_db),
            SYMON_BILLING_DB=str(cls.billing_db),
            SYMON_MEMORY_DB=str(cls.memory_db),
            SYMON_TRAINING_ROOT=str(cls.training_tmp),
            SYMON_STRIPE_ENV=str(cls.tmp_dir / "no_stripe.env"),
            SYMON_STUB_PROMPT_TOKENS="12",
            SYMON_STUB_COMPLETION_TOKENS="8",
            CUDA_VISIBLE_DEVICES="",
        )
        cls.api_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "tests" / "_stub_api_runner.py")],
            cwd=str(REPO_ROOT),
            env=api_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        flask_env = os.environ.copy()
        flask_env.update(
            PORTAL_HOST="127.0.0.1",
            PORTAL_PORT=str(cls.flask_port),
            PORTAL_API_UPSTREAM=cls.api_base,
            PORTAL_MCP_UPSTREAM="http://127.0.0.1:1",
            PORTAL_WEB_DIST_DIR=str(cls.dist_dir),
            SYMON_REQUIRE_AUTH="1",
        )
        cls.flask_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "portal" / "flask_app.py")],
            cwd=str(REPO_ROOT),
            env=flask_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        cls.chromium_bin = _find_chromium()
        cls.cdp_port = _free_port() if cls.chromium_bin else None
        cls.chrome_proc = None
        if cls.chromium_bin:
            chrome_env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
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

        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f"{cls.api_base}/health", timeout=1).read()
                urllib.request.urlopen(f"{cls.site_base}/", timeout=1).read()
                if cls.cdp_port:
                    urllib.request.urlopen(f"http://127.0.0.1:{cls.cdp_port}/json/version", timeout=1).read()
                return
            except Exception:
                time.sleep(0.15)
        cls.tearDownClass()
        raise RuntimeError("Disposable Flask, stub API, or Chromium CDP failed to start.")

    @classmethod
    def tearDownClass(cls) -> None:
        for proc in (
            getattr(cls, "chrome_proc", None),
            getattr(cls, "flask_proc", None),
            getattr(cls, "api_proc", None),
        ):
            if proc is None:
                continue
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        for d in (getattr(cls, "tmp_dir", None), getattr(cls, "user_data", None)):
            if d:
                shutil.rmtree(d, ignore_errors=True)

    def _opener(self, email: str | None = None, password: str | None = None):
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoRedirect())
        if email and password:
            st, _, body = _http(
                opener,
                "POST",
                f"{self.site_base}/api/auth/login",
                {"email": email, "password": password},
            )
            self.assertEqual(st, 200, f"Login failed for {email}: {body}")
        return opener

    async def _open_tab(self, url: str, width: int = 1280, height: int = 900, mobile: bool = False):
        import websockets

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.cdp_port}/json/new?{urllib.parse.quote(url, safe=':/?=&')}",
            method="PUT",
        )
        info = json.loads(urllib.request.urlopen(req, timeout=5).read())
        ws = await websockets.connect(info["webSocketDebuggerUrl"], max_size=10_000_000)
        cdp = _CDP(ws)
        await cdp.call("Runtime.enable")
        await cdp.call("Network.enable")
        await cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
        )
        await cdp.wait_for("document.readyState === 'complete'")
        await asyncio.sleep(0.35)
        return ws, cdp, info["id"]

    async def _close_tab(self, ws, cdp: _CDP, tid: str) -> None:
        await cdp.close()
        await ws.close()
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/close/{tid}", timeout=2).read()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 1. Server-side routing, aliases, auth boundaries & MinIO API safety
    # ------------------------------------------------------------------
    def test_01_flask_routes_aliases_404_and_server_auth(self) -> None:
        anon = self._opener()
        cust = self._opener("nav-customer@example.test", "NavCustomerPass!123")
        memb = self._opener("nav-member@example.test", "NavMemberPass!123")
        owner = self._opener("nav-owner@example.test", "NavOwnerPass!123")
        admin = self._opener("nav-admin@example.test", "NavAdminPass!123")

        # Public canonical routes return 200 (Gallery added; Design Preview retired -> 301 /)
        for pub in ("/", "/architecture/", "/gallery/", "/pricing/", "/symonchat/", "/administration/"):
            st, _, _ = _http(anon, "GET", f"{self.site_base}{pub}")
            self.assertEqual(st, 200, f"Expected 200 on {pub}, got {st}")

        # Explicit aliases & retired /design-preview redirect 301 to canonical paths preserving query string
        alias_expect = {
            "/overview": "/",
            "/home": "/",
            "/design-preview": "/",
            "/design-preview/": "/",
            "/stack": "/architecture/",
            "/chat?auth=signin": "/symonchat/?auth=signin",
            "/teach": "/learn/",
            "/training": "/symontraining/",
            "/admin": "/administration/",
            "/minio": "/administration/minio/",
            "/s3": "/administration/minio/",
            "/s3/": "/administration/minio/",
            "/checkpoints": "/administration/minio/",
            "/architecture": "/architecture/",
            "/gallery": "/gallery/",
            "/pricing": "/pricing/",
            "/learn": "/learn/",
            "/portal": "/portal/",
            "/administration/minio": "/administration/minio/",
        }
        for src, dst in alias_expect.items():
            st, hdrs, _ = _http(anon, "GET", f"{self.site_base}{src}")
            loc = hdrs.get("Location", "")
            self.assertEqual(st, 301, f"Alias {src} expected 301, got {st}")
            self.assertTrue(loc.endswith(dst), f"Alias {src} redirected to {loc}, expected suffix {dst}")

        # Retired guest trial & anonymous chat generation must be blocked server-side
        st_gs, _, _ = _http(anon, "GET", f"{self.site_base}/symonchat/api/chat/guest-status")
        self.assertEqual(st_gs, 404)
        st_gp, _, _ = _http(anon, "POST", f"{self.site_base}/symonchat/api/chat/guest", {"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(st_gp, 404)
        st_ac, _, _ = _http(anon, "POST", f"{self.site_base}/symonchat/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}], "stream": False})
        self.assertEqual(st_ac, 401)

        # Unknown paths return real HTTP 404 (never silently fall back to 200 homepage)
        for bad in ("/does-not-exist", "/symonchat/unknown", "/administration/unknown", "/foo/bar/baz"):
            st, _, _ = _http(anon, "GET", f"{self.site_base}{bad}")
            self.assertEqual(st, 404, f"Unknown path {bad} expected 404, got {st}")

        # Protected destinations: unauthenticated -> 302 -> /administration/?next=...
        protected = ("/learn/", "/symontraining/", "/portal/", "/portal/advanced/", "/administration/minio/", "/administration/users/")
        for p in protected:
            st, hdrs, _ = _http(anon, "GET", f"{self.site_base}{p}")
            self.assertEqual(st, 302, f"Unauthed {p} expected 302, got {st}")
            self.assertIn(f"/administration/?next={p}", hdrs.get("Location", ""))

        # Customer & Member denied 403 on every protected destination and admin API
        for label, cli in (("customer", cust), ("member", memb)):
            for p in protected:
                st, _, body = _http(cli, "GET", f"{self.site_base}{p}")
                self.assertEqual(st, 403, f"{label} on {p} expected 403, got {st}")
                self.assertNotIn("/administration/", body)
            for api_p in ("/api/admin/minio/checkpoints", "/api/admin/readiness", "/api/admin/users", "/api/memory"):
                st, _, _ = _http(cli, "GET", f"{self.site_base}{api_p}")
                self.assertEqual(st, 403, f"{label} on {api_p} expected 403, got {st}")

        # Unauthenticated gets 401 on admin APIs
        for api_p in ("/api/admin/minio/checkpoints", "/api/admin/readiness"):
            st_u, _, _ = _http(anon, "GET", f"{self.site_base}{api_p}")
            self.assertEqual(st_u, 401)

        # Both owner and admin accounts get identical access to protected destinations & MinIO storage
        for label, cli in (("owner", owner), ("admin", admin)):
            for p in protected:
                st, _, _ = _http(cli, "GET", f"{self.site_base}{p}")
                self.assertEqual(st, 200, f"{label} on {p} expected 200, got {st}")

        st_m, _, raw_m = _http(owner, "GET", f"{self.site_base}/api/admin/minio/checkpoints")
        self.assertEqual(st_m, 200, raw_m)
        st_m_adm, _, raw_m_adm = _http(admin, "GET", f"{self.site_base}/api/admin/minio/checkpoints")
        self.assertEqual(st_m_adm, 200, raw_m_adm)
        self.assertEqual(json.loads(raw_m), json.loads(raw_m_adm))
        payload = json.loads(raw_m)
        self.assertTrue(payload.get("read_only"))
        self.assertEqual(payload.get("bucket"), "symon-model-training")
        # Never expose loopback URLs, raw ports, private storage paths, or credentials
        for forbidden in ("127.0.0.1", "localhost", ":9000", ":9001", "/home/google", "minio-data", "MINIO_ROOT", "accessKey", "secretKey"):
            self.assertNotIn(forbidden, raw_m, f"Forbidden internal string leaked in MinIO API: {forbidden}")
        if payload.get("ok"):
            self.assertGreaterEqual(payload["count"], 0)
            self.assertIsInstance(payload["items"], list)
            self.assertEqual(len(payload["items"]), payload["count"])

    # ------------------------------------------------------------------
    # 2. Front-door browser journeys: Guest, Customer, Member, Admin
    # ------------------------------------------------------------------
    def test_02_browser_front_door_roles_viewports_and_minio(self) -> None:
        if not self.chromium_bin:
            self.skipTest("Chromium not installed")
        try:
            import websockets  # noqa: F401
        except ImportError:
            self.skipTest("websockets package required for CDP browser checks")

        shot_dir_raw = os.environ.get("SYMON_CAPTURE_SCREENSHOTS_DIR", "").strip()
        shot_dir = Path(shot_dir_raw) if shot_dir_raw else None
        if shot_dir:
            shot_dir.mkdir(parents=True, exist_ok=True)

        async def snap(cdp: _CDP, name: str) -> None:
            if not shot_dir:
                return
            import base64
            res = await cdp.call("Page.captureScreenshot", {"format": "png"})
            if res.get("data"):
                (shot_dir / f"{name}.png").write_bytes(base64.b64decode(res["data"]))

        async def run() -> None:
            # --- A. SIGNED-OUT VISITOR across 320px, 390px, 1280px (no guest trial, Design Preview retired) ---
            for width, height, mobile in ((320, 568, True), (390, 844, True), (1280, 900, False)):
                ws, cdp, tid = await self._open_tab(f"{self.site_base}/", width, height, mobile)
                try:
                    if width in (320, 390, 1280):
                        await snap(cdp, f"01_overview_{width}px")
                    if mobile:
                        await cdp.eval("document.getElementById('btn-mobile-rail').click()")
                        await asyncio.sleep(0.2)
                    guest_nav = await cdp.eval("""(() => {
                      const items = [...document.querySelectorAll('.side-drawer a[data-nav-id]')];
                      const heights = items.map(a => Math.round(a.getBoundingClientRect().height));
                      const sendBtn = document.getElementById('btn-sc-send');
                      const plusBtn = document.getElementById('btn-sc-plugins');
                      const removedControls = document.querySelectorAll('.composer-mode-bar, #btn-reasoning-toggle, .welcome-chip, #composer-model-select').length;
                      const bodyText = document.body.textContent || '';
                      return {
                        ids: items.map(a => a.dataset.navId),
                        minH: heights.length ? Math.min(...heights) : 0,
                        overflow: document.documentElement.scrollWidth - window.innerWidth,
                        hasSendBtn: Boolean(sendBtn),
                        hasModelSel: Boolean(plusBtn) && removedControls === 0,
                        sendH: sendBtn ? Math.round(sendBtn.getBoundingClientRect().height) : 0,
                        hasGuestTrialCopy: /3 free|three-message|3-message/i.test(bodyText),
                      };
                    })()""")
                    self.assertEqual(guest_nav["ids"], ["overview", "gallery", "pricing"])
                    self.assertNotIn("architecture", guest_nav["ids"])
                    self.assertNotIn("symonchat", guest_nav["ids"])
                    self.assertNotIn("design-preview", guest_nav["ids"])
                    self.assertTrue(guest_nav["hasSendBtn"], "Home landing chatbox Send button missing")
                    self.assertTrue(guest_nav["hasModelSel"], "Home landing unified + menu missing or legacy controls remain")
                    self.assertFalse(guest_nav["hasGuestTrialCopy"], "Retired 3-message guest trial copy still present on /")
                    self.assertGreaterEqual(guest_nav["sendH"], 44, f"Home Send button <44px at {width}px")
                    self.assertLessEqual(guest_nav["overflow"], 0, f"Overview overflow at {width}px")
                    if mobile:
                        self.assertGreaterEqual(guest_nav["minH"], 44, f"Mobile tap target <44px at {width}px")

                    # Walk Overview -> Gallery -> Pricing -> Back/Forward -> Reload -> Home -> Chat with Symon (sign-in gate)
                    if width == 390:
                        await cdp.eval("document.querySelector('a[data-nav-id=\"gallery\"]').click()")
                        await cdp.wait_for("window.location.pathname === '/gallery/' && document.querySelector('[data-page-state=\"gallery\"]') !== null")
                        self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
                        await snap(cdp, "02_gallery_390px")

                        await cdp.eval("document.getElementById('btn-mobile-rail').click()")
                        await asyncio.sleep(0.15)
                        await cdp.eval("document.querySelector('a[data-nav-id=\"pricing\"]').click()")
                        await cdp.wait_for("window.location.pathname === '/pricing/'")
                        self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)

                        # Browser Back -> Gallery, Forward -> Pricing
                        await cdp.eval("window.history.back()")
                        await cdp.wait_for("window.location.pathname === '/gallery/'")
                        await cdp.eval("window.history.forward()")
                        await cdp.wait_for("window.location.pathname === '/pricing/'")

                        # Reload Pricing directly and verify all 4 purchase options fit simultaneously on mobile without scroll
                        await cdp.call("Page.reload")
                        await cdp.wait_for("document.readyState === 'complete' && window.location.pathname === '/pricing/' && document.body.textContent.includes('One-Time Token Packs')")
                        pricing_fit = await cdp.eval("""(() => {
                          const rows = [...document.querySelectorAll('#pricing [data-pack-id]')];
                          const vh = window.innerHeight;
                          const bodyTxt = document.body.textContent || '';
                          return {
                            ids: rows.map(r => r.dataset.packId),
                            modes: rows.map(r => r.dataset.billingMode),
                            allVisibleNoScroll: rows.every(r => {
                              const b = r.getBoundingClientRect();
                              return b.top >= 0 && b.bottom <= vh;
                            }),
                            hasFeeDrag: /fee drag/i.test(bodyTxt),
                            hasTermsLink: !!document.querySelector('#pricing a[href=\"/terms/\"]'),
                          };
                        })()""")
                        self.assertEqual(pricing_fit["ids"], ["starter", "pro", "power", "pro_monthly"])
                        self.assertEqual(pricing_fit["modes"], ["one_time", "one_time", "one_time", "subscription"])
                        self.assertTrue(pricing_fit["allVisibleNoScroll"], f"Pricing options overflow iPhone viewport: {pricing_fit}")
                        self.assertFalse(pricing_fit["hasFeeDrag"], "Internal terminology 'fee drag' leaked to UI")
                        self.assertTrue(pricing_fit["hasTermsLink"])

                        # Return to Overview via bottom tab bar, submit from home chatbox -> response feed prompts top-right Sign in/up/Tokens
                        await cdp.eval("document.querySelector('.bottom-tabbar a[href=\"/\"]').click()")
                        await cdp.wait_for("window.location.pathname === '/' && !!document.getElementById('btn-sc-send')")
                        await cdp.eval("""(() => {
                          const ta = document.getElementById('sc-input');
                          const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                          s.call(ta, 'Hello Symon');
                          ta.dispatchEvent(new Event('input', { bubbles: true }));
                          document.getElementById('btn-sc-send').click();
                        })()""")
                        await cdp.wait_for("document.querySelector('[data-guest-auth-prompt=\"1\"]') !== null")
                        await cdp.eval("document.getElementById('guest-signin-cta').click()")
                        await cdp.wait_for(
                            "window.location.pathname === '/symonchat/' && document.querySelector('#sc-auth-view[data-auth-state=\"signed-out\"]') !== null"
                        )
                        signed_out_chat = await cdp.eval("""(() => ({
                          hasComposer: !!document.getElementById('sc-input'),
                          hasGuestPill: !!document.getElementById('sc-guest-pill'),
                          hasSignInForm: !!document.getElementById('sc-signin-form'),
                          overflow: document.documentElement.scrollWidth - window.innerWidth,
                        }))()""")
                        self.assertFalse(signed_out_chat["hasComposer"], "Signed-out /symonchat/ must not expose generation composer")
                        self.assertFalse(signed_out_chat["hasGuestPill"], "Retired guest pill still visible")
                        self.assertTrue(signed_out_chat["hasSignInForm"])
                        self.assertLessEqual(signed_out_chat["overflow"], 0)
                        await snap(cdp, "03_chat_signed_out_390px")

                        # Verify anonymous browser fetch cannot generate on any chat path
                        anon_codes = await cdp.eval("""(async () => {
                          const r1 = await fetch('/symonchat/v1/chat/completions', {
                            method: 'POST',
                            credentials: 'same-origin',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ messages: [{ role: 'user', content: 'Hello' }], stream: true }),
                          });
                          const r2 = await fetch('/symonchat/api/chat/guest', {
                            method: 'POST',
                            credentials: 'same-origin',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ messages: [{ role: 'user', content: 'Hello' }], stream: true }),
                          });
                          return { v1: r1.status, guest: r2.status };
                        })()""")
                        self.assertEqual(anon_codes["v1"], 401)
                        self.assertEqual(anon_codes["guest"], 404)

                        # Direct /design-preview/ redirects to /
                        await cdp.call("Page.navigate", {"url": f"{self.site_base}/design-preview/"})
                        await cdp.wait_for("window.location.pathname === '/' && !!document.getElementById('btn-sc-send')")

                        # Direct unknown URL -> honest 404 NotFoundPage with recovery back to /
                        await cdp.call("Page.navigate", {"url": f"{self.site_base}/unknown-route-xyz"})
                        await cdp.wait_for("document.querySelector('[data-page-state=\"not-found\"]') !== null")
                        await cdp.eval("document.querySelector('[data-page-state=\"not-found\"] a[href=\"/\"]').click()")
                        await cdp.wait_for("window.location.pathname === '/'")
                finally:
                    await self._close_tab(ws, cdp, tid)

            # --- B. CUSTOMER (signed-in metered chat + 402 + denial on admin/portal) ---
            ws, cdp, tid = await self._open_tab(f"{self.site_base}/symonchat/", 390, 844, True)
            try:
                await cdp.wait_for("!!document.getElementById('sc-in-email')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.getElementById('sc-in-email'), 'nav-customer@example.test');
                  setVal(document.getElementById('sc-in-pw'), 'NavCustomerPass!123');
                  document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("document.getElementById('sc-balance-pill')?.textContent?.trim() === '20 tok'")

                # Verify customer metered stream + debit to 0 + Buy Tokens modal on 0 balance
                await cdp.eval("""(() => {
                  const inp = document.getElementById('sc-input');
                  const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                  s.call(inp, 'Customer metered prompt');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await asyncio.sleep(0.1)
                await cdp.eval("document.getElementById('btn-sc-send').click()")
                await cdp.wait_for("document.querySelector('#sc-log .asst-body')?.textContent?.includes('Stubbed stream reply.') && document.getElementById('sc-balance-pill')?.textContent?.trim() === '0 tok'")
                await snap(cdp, "04_chat_signed_in_390px")

                # Walk back to / as signed-in customer -> drawer has only permitted routes
                await cdp.eval("document.getElementById('btn-mobile-rail').click()")
                await asyncio.sleep(0.15)
                cust_nav = await cdp.eval("[...document.querySelectorAll('.side-drawer a[data-nav-id]')].map(a => a.dataset.navId)")
                self.assertEqual(cust_nav, ["overview", "gallery", "pricing"])

                # Visiting /administration/ as customer shows honest Access Restricted UI
                await cdp.call("Page.navigate", {"url": f"{self.site_base}/administration/"})
                await cdp.wait_for("document.querySelector('[data-access-state=\"forbidden\"]') !== null")

                # Sign out cleanly
                await cdp.eval("document.querySelector('.shell-topbar-right button').click()")
                await cdp.wait_for("document.body.textContent.includes('Administrator Sign In')")
            finally:
                await self._close_tab(ws, cdp, tid)

            # --- C. MEMBER with custom granted route (/qa-member-lab) ---
            ws, cdp, tid = await self._open_tab(f"{self.site_base}/symonchat/?auth=signin", 1280, 900, False)
            try:
                await cdp.wait_for("!!document.getElementById('sc-in-email')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.getElementById('sc-in-email'), 'nav-member@example.test');
                  setVal(document.getElementById('sc-in-pw'), 'NavMemberPass!123');
                  document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("document.getElementById('sc-user-sub')?.textContent?.includes('nav-member@example.test')")
                await cdp.eval("document.querySelector('a[data-nav-id=\"overview\"]').click()")
                await cdp.wait_for("window.location.pathname === '/'")
                await cdp.wait_for("document.querySelector('[data-nav-group=\"access\"] a[href=\"/qa-member-lab/\"]') !== null")
                memb_nav = await cdp.eval("[...document.querySelectorAll('.side-drawer a[data-nav-id]')].map(a => a.dataset.navId)")
                self.assertIn("custom:/qa-member-lab", memb_nav)
                self.assertNotIn("administration", memb_nav)
                self.assertNotIn("minio", memb_nav)
                self.assertNotIn("learn", memb_nav)
                self.assertNotIn("training", memb_nav)
                # Sign out
                await cdp.eval("document.querySelector('.drawer-foot button[aria-label=\"Sign Out\"]').click()")
                await asyncio.sleep(0.3)
            finally:
                await self._close_tab(ws, cdp, tid)

            # --- D. OWNER / ADMIN: expired sign-in return (?next=) + full walk from / across 320px/390px/1280px ---
            ws, cdp, tid = await self._open_tab(f"{self.site_base}/administration/minio/", 390, 844, True)
            try:
                # Server 302 redirected unauthenticated visit -> /administration/?next=/administration/minio/
                await cdp.wait_for("window.location.pathname === '/administration/' && (window.location.search.includes('next=%2Fadministration%2Fminio%2F') || window.location.search.includes('next=/administration/minio/')) && !!document.querySelector('input[name=\"email\"]')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.querySelector('input[name=\"email\"]'), 'nav-owner@example.test');
                  setVal(document.querySelector('input[name=\"password\"]'), 'NavOwnerPass!123');
                  document.querySelector('form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                # Must return automatically to /administration/minio/ after login!
                await cdp.wait_for("window.location.pathname === '/administration/minio/' && !!document.getElementById('minio-browser')")

                # Verify read-only MinIO browser renders cleanly without loopback/private leaks
                minio_ui = await cdp.eval("""(() => {
                  const text = document.getElementById('minio-browser')?.textContent || '';
                  const links = [...document.querySelectorAll('#minio-browser a')].map(a => a.getAttribute('href') || '');
                  return {
                    text,
                    links,
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                    hasSearch: !!document.getElementById('minio-search'),
                  };
                })()""")
                self.assertLessEqual(minio_ui["overflow"], 0, "MinIO browser overflow at 390px")
                self.assertTrue(minio_ui["hasSearch"])
                self.assertIn("symon-model-training", minio_ui["text"])
                self.assertIn("read-only", minio_ui["text"].lower())
                for forbidden in ("127.0.0.1", ":9000", ":9001", "/home/google", "Push Local", "Delete"):
                    self.assertNotIn(forbidden, minio_ui["text"], f"Forbidden text in MinIO browser: {forbidden}")
                self.assertFalse(any("127.0.0.1" in href or ":900" in href for href in minio_ui["links"]))
                await snap(cdp, "07_admin_minio_390px")

                # Verify Administration Users tab renders cleanly on /administration/minio/ drawer & header
                admin_tab_check = await cdp.eval("""(() => {
                  const tabs = [...document.querySelectorAll('[data-admin-tab]')];
                  return {
                    ids: tabs.map(t => t.dataset.adminTab),
                    active: tabs.find(t => t.getAttribute('aria-selected') === 'true')?.dataset.adminTab,
                  };
                })()""")
                self.assertEqual(admin_tab_check["ids"], ["users"])

                # Walk back to front door (/): zero Admin links must appear on customer pages even when signed in as owner!
                await cdp.eval("document.getElementById('btn-mobile-rail').click()")
                await asyncio.sleep(0.15)
                await cdp.eval("document.querySelector('a[data-nav-id=\"overview\"]').click()")
                await cdp.wait_for("window.location.pathname === '/'")

                for width, height, mobile in ((320, 568, True), (390, 844, True), (1280, 900, False)):
                    await cdp.call(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
                    )
                    await asyncio.sleep(0.15)
                    if mobile:
                        await cdp.eval("if (!document.querySelector('.side-drawer.open')) document.getElementById('btn-mobile-rail').click()")
                        await asyncio.sleep(0.15)
                    admin_nav = await cdp.eval("""(() => {
                      const apps = [...document.querySelectorAll('[data-nav-group=\"apps\"] a[data-nav-id]')];
                      const adminLinks = [...document.querySelectorAll('[data-nav-group=\"admin\"] a[data-nav-id]')];
                      const allItems = [...document.querySelectorAll('.side-drawer a[data-nav-id]')];
                      return {
                        appIds: apps.map(a => a.dataset.navId),
                        adminIds: adminLinks.map(a => a.dataset.navId),
                        minH: Math.round(Math.min(...allItems.map(a => a.getBoundingClientRect().height))),
                        overflow: document.documentElement.scrollWidth - window.innerWidth,
                      };
                    })()""")
                    self.assertEqual(admin_nav["appIds"], [])
                    self.assertEqual(admin_nav["adminIds"], [])
                    self.assertLessEqual(admin_nav["overflow"], 0, f"Admin home overflow at {width}px")
                    if mobile:
                        self.assertGreaterEqual(admin_nav["minH"], 44, f"Admin tap target <44px at {width}px")

                # Direct navigation to /learn/, save a real correction to temp SQLite & verify it renders!
                await cdp.call("Page.navigate", {"url": f"{self.site_base}/learn/"})
                await cdp.wait_for("window.location.pathname === '/learn/' && !!document.getElementById('learn-prompt')")
                await cdp.eval("""(() => {
                  const setTa = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setTa(document.getElementById('learn-prompt'), 'What port is portal on?');
                  setTa(document.getElementById('learn-desired'), 'Portal runs on port 8000.');
                  document.querySelector('form button[type=\"submit\"]').click();
                })()""")
                await cdp.wait_for("document.body.textContent.includes('Portal runs on port 8000.')")

                # Direct navigation to /portal/ and verify unified Commercial Readiness + Advanced across 320/390/1280px
                await cdp.call("Page.navigate", {"url": f"{self.site_base}/portal/"})
                await cdp.wait_for("window.location.pathname === '/portal/' && document.querySelector('[data-portal-view=\"readiness\"]') !== null")
                await cdp.wait_for("document.querySelector('[data-gate-id=\"held_out_chat_quality\"]') !== null")
                for width, height, mobile in ((320, 568, True), (390, 844, True), (1280, 900, False)):
                    await cdp.call(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
                    )
                    await asyncio.sleep(0.15)
                    p_check = await cdp.eval("""(() => ({
                      tabs: [...document.querySelectorAll('[data-portal-tab]')].map(t => t.dataset.portalTab),
                      activeTab: document.querySelector('[data-portal-tab][aria-selected=\"true\"]')?.dataset.portalTab,
                      overflow: document.documentElement.scrollWidth - window.innerWidth,
                      text: document.body.textContent || '',
                    }))()""")
                    self.assertEqual(p_check["tabs"], ["readiness", "system", "advanced", "mcp", "engineering"])
                    self.assertEqual(p_check["activeTab"], "readiness")
                    self.assertIn("Commercial Readiness", p_check["text"])
                    self.assertIn("Release Gate:", p_check["text"])
                    self.assertLessEqual(p_check["overflow"], 0, f"Portal Readiness overflow at {width}px")
                    if width in (320, 390, 1280):
                        await snap(cdp, f"05_portal_readiness_{width}px")

                # Switch to Portal -> Engineering and verify engineering overview renders cleanly
                await cdp.eval("document.querySelector('[data-portal-tab=\"engineering\"]').click()")
                await cdp.wait_for("window.location.pathname === '/portal/engineering/' && document.querySelector('[data-portal-view=\"engineering\"]') !== null")
                eng_text = await cdp.eval("document.querySelector('[data-portal-view=\"engineering\"]').textContent || ''")
                self.assertIn("SymonStack Engineering Platform", eng_text)
                self.assertIn("115 Capabilities", eng_text)
                await cdp.eval("document.querySelector('[data-portal-tab=\"readiness\"]').click()")
                await cdp.wait_for("window.location.pathname === '/portal/'")

                # Switch to Portal -> Advanced and verify planned tracks are explicitly NOT runnable
                await cdp.eval("document.querySelector('[data-portal-tab=\"advanced\"]').click()")
                await cdp.wait_for("window.location.pathname === '/portal/advanced/' && document.querySelector('[data-portal-view=\"advanced\"]') !== null")
                adv_check = await cdp.eval("""(() => {
                  const planned = [...document.querySelectorAll('[data-planned-track]')];
                  const plannedButtons = planned.reduce((acc, el) => acc + el.querySelectorAll('button').length, 0);
                  return { plannedCount: planned.length, plannedButtons, overflow: document.documentElement.scrollWidth - window.innerWidth };
                })()""")
                self.assertEqual(adv_check["plannedCount"], 7)
                self.assertEqual(adv_check["plannedButtons"], 0, "Planned tracks must NOT look runnable")
                self.assertLessEqual(adv_check["overflow"], 0)
                await snap(cdp, "06_portal_advanced_1280px")

                # Direct navigation from Portal -> MinIO, check 320px overflow & live search/filter
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 320, "height": 568, "deviceScaleFactor": 2, "mobile": True})
                await asyncio.sleep(0.15)
                await cdp.call("Page.navigate", {"url": f"{self.site_base}/administration/minio/"})
                await cdp.wait_for("window.location.pathname === '/administration/minio/' && !!document.getElementById('minio-browser')")
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0, "MinIO overflow at 320px")
                await snap(cdp, "07_admin_minio_320px")

                # Verify MinIO search narrows results cleanly (when live MinIO is online)
                has_items = await cdp.eval("document.querySelectorAll('#minio-browser .admin-row').length > 0")
                if has_items:
                    await cdp.eval("""(() => {
                      const el = document.getElementById('minio-search');
                      const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                      s.call(el, 'repro-36k');
                      el.dispatchEvent(new Event('input', { bubbles: true }));
                    })()""")
                    await asyncio.sleep(0.15)
                    repro_rows = await cdp.eval("document.querySelectorAll('#minio-browser .admin-row').length")
                    self.assertGreaterEqual(repro_rows, 4, "Expected >=4 repro-36k checkpoint rows in MinIO browser")

                # Verify Administration Users default + Routes direct URL + MinIO reload & desktop screenshot
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                await asyncio.sleep(0.15)
                await snap(cdp, "08_admin_minio_1280px")
                await cdp.call("Page.navigate", {"url": f"{self.site_base}/administration/routes/"})
                await cdp.wait_for("window.location.pathname === '/administration/routes/'")
                await cdp.eval("window.history.back()")
                await cdp.wait_for("window.location.pathname === '/administration/minio/'")
                await cdp.eval("window.history.forward()")
                await cdp.wait_for("window.location.pathname === '/administration/routes/'")
                await cdp.call("Page.reload")
                await cdp.wait_for("document.readyState === 'complete' && window.location.pathname === '/administration/routes/'")

                # Expired session test: revoke all owner sessions server-side -> visiting /symontraining/ redirects -> login returns to /symontraining/
                for sess in self.auth.list_sessions():
                    if sess["email"] == "nav-owner@example.test":
                        self.auth.revoke_session_by_id(sess["id"])
                await cdp.call("Page.navigate", {"url": f"{self.site_base}/symontraining/"})
                await cdp.wait_for("window.location.pathname === '/administration/' && window.location.search.includes('next=') && !!document.querySelector('input[name=\"email\"]')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.querySelector('input[name=\"email\"]'), 'nav-owner@example.test');
                  setVal(document.querySelector('input[name=\"password\"]'), 'NavOwnerPass!123');
                  document.querySelector('form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("window.location.pathname === '/symontraining/' && document.querySelector('[data-portal-view=\"readiness\"]') !== null")
                await cdp.call("Network.clearBrowserCookies")
            finally:
                await self._close_tab(ws, cdp, tid)

            # --- E. WRONG-ROLE SIGN-IN RETURN: customer signing in at /administration/?next=/symontraining/ gets Access Restricted (no 403 loop) ---
            ws, cdp, tid = await self._open_tab(f"{self.site_base}/symontraining/", 390, 844, True)
            try:
                await cdp.wait_for("window.location.pathname === '/administration/' && window.location.search.includes('next=') && !!document.querySelector('input[name=\"email\"]')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.querySelector('input[name=\"email\"]'), 'nav-customer@example.test');
                  setVal(document.querySelector('input[name=\"password\"]'), 'NavCustomerPass!123');
                  document.querySelector('form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("document.querySelector('[data-access-state=\"forbidden\"]') !== null")
                self.assertEqual(await cdp.eval("window.location.pathname"), "/administration/")
            finally:
                await self._close_tab(ws, cdp, tid)

        asyncio.run(run())

    # ------------------------------------------------------------------
    # 3. Signed-in browser screenshot flow: Hello -> Kalshi MCP -> Follow-up
    #    plus connected local read-only fixture tool attribution
    # ------------------------------------------------------------------
    def test_03_browser_connector_grounding_and_screenshot_flow(self) -> None:
        if not self.chromium_bin:
            self.skipTest("Chromium not installed")
        try:
            import websockets  # noqa: F401
        except ImportError:
            self.skipTest("websockets package required for CDP browser checks")

        shot_dir_raw = os.environ.get("SYMON_CAPTURE_SCREENSHOTS_DIR", "").strip()
        shot_dir = Path(shot_dir_raw) if shot_dir_raw else None
        if shot_dir:
            shot_dir.mkdir(parents=True, exist_ok=True)

        async def snap(cdp: _CDP, name: str) -> None:
            if not shot_dir:
                return
            import base64
            res = await cdp.call("Page.captureScreenshot", {"format": "png"})
            if res.get("data"):
                (shot_dir / f"{name}.png").write_bytes(base64.b64decode(res["data"]))

        # Seed a fresh signed-in user with enough balance for multiple turns
        self.auth.register_customer("conn-browser@example.test", "ConnBrowserPass!123")
        cb_user = next(u for u in self.auth.list_users() if u["email"] == "conn-browser@example.test")
        self.billing.credit_tokens(
            user_id=cb_user["id"], email=cb_user["email"], tokens=100, kind="admin_grant", note="conn browser seed"
        )

        async def run_not_configured() -> None:
            ws, cdp, tid = await self._open_tab(f"{self.site_base}/symonchat/", 390, 844, True)
            try:
                await cdp.call("Network.clearBrowserCookies")
                await cdp.call("Page.reload")
                await cdp.wait_for("!!document.getElementById('sc-in-email')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.getElementById('sc-in-email'), 'conn-browser@example.test');
                  setVal(document.getElementById('sc-in-pw'), 'ConnBrowserPass!123');
                  document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("document.getElementById('sc-balance-pill')?.textContent?.trim() === '100 tok'")

                # Open Plugins picker -> verify server reports Kalshi MCP not_configured even after saving a browser URL
                await cdp.eval("document.querySelector('button.plugin-trigger').click()")
                await cdp.wait_for("!!document.getElementById('plus-open-connectors')")
                await cdp.eval("document.getElementById('plus-open-connectors').click()")
                await cdp.wait_for("document.querySelector('[data-connector-id=\"kalshi_mcp\"][data-connector-state=\"not_configured\"]') !== null")
                await cdp.eval("document.getElementById('sc-plugins-custom').click()")
                await cdp.wait_for("!!document.getElementById('sc-plugin-url')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.getElementById('sc-plugin-name'), 'Kalshi MCP Bookmark');
                  setVal(document.getElementById('sc-plugin-url'), 'https://api.elections.kalshi.com/mcp');
                  document.getElementById('sc-plugins-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("document.getElementById('sc-plugins-message')?.textContent?.includes('Not connected to chat')")
                # Server connector status MUST still be not_configured!
                still_unconf = await cdp.eval("document.querySelector('[data-connector-id=\"kalshi_mcp\"]')?.dataset?.connectorState")
                self.assertEqual(still_unconf, "not_configured")
                await cdp.eval("document.getElementById('sc-plugins-close').click()")
                await asyncio.sleep(0.15)

                async def send_prompt(text: str, expect_turns: int) -> None:
                    await cdp.eval(f"""(() => {{
                      const inp = document.getElementById('sc-input');
                      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                      s.call(inp, {json.dumps(text)});
                      inp.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    }})()""")
                    await asyncio.sleep(0.08)
                    await cdp.eval("document.getElementById('btn-sc-send').click()")
                    await cdp.wait_for(
                        f"document.querySelectorAll('#sc-log .turn.assistant').length === {expect_turns} && "
                        "document.querySelectorAll('#sc-log .asst-body.cursor-blink').length === 0"
                    )

                # Turn 1: "Hello" -> real model reply, ZERO tool attribution
                await send_prompt("Hello", 1)
                t1_state = await cdp.eval("""(() => {
                  const turns = [...document.querySelectorAll('#sc-log .turn.assistant')];
                  return {
                    text: turns[0].querySelector('.asst-body')?.textContent || '',
                    hasTool: !!turns[0].querySelector('[data-tool-executions]'),
                    bal: document.getElementById('sc-balance-pill')?.textContent?.trim(),
                  };
                })()""")
                self.assertIn("Stubbed stream reply.", t1_state["text"])
                self.assertFalse(t1_state["hasTool"], "Normal non-tool reply must NOT display a tool indicator")
                self.assertEqual(t1_state["bal"], "80 tok")

                # Turn 2: "can you see my kalshi mcp?" -> truthful server status + real execution record + 0 tokens debited
                await send_prompt("can you see my kalshi mcp?", 2)
                t2_state = await cdp.eval("""(() => {
                  const turns = [...document.querySelectorAll('#sc-log .turn.assistant')];
                  const chip = turns[1].querySelector('[data-tool-execution-id]');
                  return {
                    text: turns[1].querySelector('.asst-body')?.textContent || '',
                    execId: chip?.dataset?.toolExecutionId || null,
                    connId: chip?.dataset?.connectorId || null,
                    connState: chip?.dataset?.connectorState || null,
                    toolName: chip?.dataset?.toolName || null,
                    bal: document.getElementById('sc-balance-pill')?.textContent?.trim(),
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                  };
                })()""")
                self.assertIn("not configured", t2_state["text"].lower())
                self.assertNotIn("Kalshi:", t2_state["text"])
                self.assertNotIn("Machine:", t2_state["text"])
                self.assertTrue(t2_state["execId"] and t2_state["execId"].startswith("exec_"))
                self.assertEqual(t2_state["connId"], "kalshi_mcp")
                self.assertEqual(t2_state["connState"], "not_configured")
                self.assertEqual(t2_state["toolName"], "connector_status_check")
                self.assertEqual(t2_state["bal"], "80 tok", "Connector status check must not debit wallet")
                self.assertLessEqual(t2_state["overflow"], 0)
                await snap(cdp, "09_chat_connector_not_configured_390px")

                # Turn 3: normal non-tool follow-up -> routes back to model with ZERO tool attribution!
                await send_prompt("Tell me one short thing about oceans.", 3)
                t3_state = await cdp.eval("""(() => {
                  const turns = [...document.querySelectorAll('#sc-log .turn.assistant')];
                  return {
                    text: turns[2].querySelector('.asst-body')?.textContent || '',
                    hasTool: !!turns[2].querySelector('[data-tool-executions]'),
                    bal: document.getElementById('sc-balance-pill')?.textContent?.trim(),
                  };
                })()""")
                self.assertIn("Stubbed stream reply.", t3_state["text"])
                self.assertFalse(t3_state["hasTool"], "Non-tool follow-up must NOT display a tool indicator")
                self.assertEqual(t3_state["bal"], "60 tok")
            finally:
                await self._close_tab(ws, cdp, tid)

        asyncio.run(run_not_configured())

        # Part B: Local read-only CONNECTED fixture -> allowlisted tool call with visible browser attribution!
        conn_api_port = _free_port()
        conn_flask_port = _free_port()
        conn_api_env = {
            **os.environ,
            "API_PORT": str(conn_api_port),
            "SYMON_AUTOLOAD": "0",
            "SYMON_REQUIRE_AUTH": "1",
            "SYMON_AUTH_DB": str(self.auth_db),
            "SYMON_BILLING_DB": str(self.billing_db),
            "SYMON_MEMORY_DB": str(self.memory_db),
            "SYMON_TRAINING_ROOT": str(self.training_tmp),
            "SYMON_STRIPE_ENV": str(self.tmp_dir / "no_stripe.env"),
            "SYMON_STUB_PROMPT_TOKENS": "12",
            "SYMON_STUB_COMPLETION_TOKENS": "8",
            "SYMON_TEST_KALSHI_FIXTURE": "connected",
            "CUDA_VISIBLE_DEVICES": "",
        }
        conn_api_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "tests" / "_stub_api_runner.py")],
            cwd=str(REPO_ROOT),
            env=conn_api_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        conn_flask_env = {
            **os.environ,
            "PORTAL_HOST": "127.0.0.1",
            "PORTAL_PORT": str(conn_flask_port),
            "PORTAL_API_UPSTREAM": f"http://127.0.0.1:{conn_api_port}",
            "PORTAL_MCP_UPSTREAM": "http://127.0.0.1:1",
            "PORTAL_WEB_DIST_DIR": str(self.dist_dir),
            "SYMON_REQUIRE_AUTH": "1",
        }
        conn_flask_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "portal" / "flask_app.py")],
            cwd=str(REPO_ROOT),
            env=conn_flask_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            conn_ready = False
            deadline = time.time() + 15
            while time.time() < deadline:
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{conn_api_port}/health", timeout=1).read()
                    urllib.request.urlopen(f"http://127.0.0.1:{conn_flask_port}/", timeout=1).read()
                    conn_ready = True
                    break
                except Exception:
                    time.sleep(0.15)
            self.assertTrue(conn_ready, "Connected-fixture API/Flask failed to start")
            conn_base = f"http://127.0.0.1:{conn_flask_port}"

            async def run_connected_fixture() -> None:
                ws, cdp, tid = await self._open_tab(f"{conn_base}/symonchat/", 390, 844, True)
                try:
                    await cdp.call("Network.clearBrowserCookies")
                    await cdp.call("Page.reload")
                    await cdp.wait_for("!!document.getElementById('sc-in-email')")
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'conn-browser@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'ConnBrowserPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("!!document.getElementById('sc-input')")

                    # Run allowlisted read-only tool call in real browser chat UI
                    await cdp.eval("""(() => {
                      const inp = document.getElementById('sc-input');
                      const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                      s.call(inp, 'Check Kalshi exchange status');
                      inp.dispatchEvent(new Event('input', { bubbles: true }));
                    })()""")
                    await asyncio.sleep(0.08)
                    await cdp.eval("document.getElementById('btn-sc-send').click()")
                    await cdp.wait_for(
                        "document.querySelector('[data-tool-name=\"get_exchange_status\"][data-tool-status=\"ok\"]') !== null && "
                        "document.querySelectorAll('#sc-log .asst-body.cursor-blink').length === 0"
                    )
                    res = await cdp.eval("""(() => {
                      const chip = document.querySelector('[data-tool-name="get_exchange_status"]');
                      const body = document.querySelector('#sc-log .asst-body')?.textContent || '';
                      return {
                        body,
                        execId: chip?.dataset?.toolExecutionId || null,
                        connState: chip?.dataset?.connectorState || null,
                        status: chip?.dataset?.toolStatus || null,
                        overflow: document.documentElement.scrollWidth - window.innerWidth,
                      };
                    })()""")
                    self.assertIn("Exchange active, trading_active=true (local read-only fixture)", res["body"])
                    self.assertTrue(res["execId"] and res["execId"].startswith("exec_"))
                    self.assertEqual(res["connState"], "connected")
                    self.assertEqual(res["status"], "ok")
                    self.assertLessEqual(res["overflow"], 0)
                    await snap(cdp, "10_chat_connector_connected_tool_390px")
                finally:
                    await self._close_tab(ws, cdp, tid)

            asyncio.run(run_connected_fixture())
        finally:
            for p in (conn_flask_proc, conn_api_proc):
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()

    def test_04_disabled_chat_and_model_indicators_truthful(self) -> None:
        """Verify Landing, Signed-Out, Customer, and Admin SymonChat all accurately show disabled states."""
        if not self.cdp_port:
            self.skipTest("Chromium not found for browser indicator check")

        owner_http = self._opener("nav-owner@example.test", "NavOwnerPass!123")
        try:
            # 1. Disable Customer Chat -> check Landing /, signed-out /symonchat/, and Admin /symonchat/
            st_off, _, _ = _http(
                owner_http,
                "PUT",
                f"{self.site_base}/api/admin/settings/customer_chat_enabled",
                {"enabled": False, "note": "indicator audit"},
            )
            self.assertEqual(st_off, 200)

            async def run_disabled_audit() -> None:
                # 1a. Landing & signed-out SymonChat
                ws, cdp, tid = await self._open_tab(f"{self.site_base}/", 390, 844, True)
                try:
                    await cdp.call("Network.clearBrowserCookies")
                    await cdp.call("Page.reload")
                    await cdp.wait_for("document.querySelector('[data-public-chat-state]')?.dataset?.publicChatState === 'Chat disabled'")
                    home_pill = await cdp.eval("document.querySelector('.status-pill')?.textContent?.trim() || ''")
                    self.assertIn("disabled", home_pill.lower())

                    await cdp.call("Page.navigate", {"url": f"{self.site_base}/symonchat/"})
                    await cdp.wait_for("document.querySelector('[data-chat-status-banner=\"1\"]') !== null")
                    signed_out_banner = await cdp.eval("document.querySelector('[data-chat-status-banner=\"1\"]')?.textContent || ''")
                    self.assertIn("disabled", signed_out_banner.lower())

                    # 1b. Owner signed in on /symonchat/ must NOT falsely show "Ready"
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'nav-owner@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'NavOwnerPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("document.querySelector('#sc-chat-paused-banner [data-chat-paused=\"admin-bypass\"]') !== null")
                    admin_view = await cdp.eval("""(() => ({
                      foot: document.getElementById('sc-foot-status')?.textContent?.trim() || '',
                      tone: document.getElementById('sc-foot-status')?.dataset?.chatTone || '',
                      sub: document.getElementById('sc-model-chip')?.textContent?.trim() || '',
                      banner: document.getElementById('sc-chat-paused-banner')?.textContent || '',
                      placeholder: document.getElementById('sc-input')?.placeholder || '',
                    }))()""")
                    self.assertNotEqual(admin_view["foot"], "Ready")
                    self.assertEqual(admin_view["tone"], "warn")
                    self.assertIn("Customer Chat Disabled", admin_view["sub"])
                    self.assertIn("DISABLED", admin_view["banner"])
                    self.assertIn("disabled", admin_view["placeholder"].lower())
                finally:
                    await cdp.call("Network.clearBrowserCookies")
                    await self._close_tab(ws, cdp, tid)

                # 1c. Customer signed in on /symonchat/ sees locked composer + Disabled status
                ws, cdp, tid = await self._open_tab(f"{self.site_base}/symonchat/", 390, 844, True)
                try:
                    await cdp.wait_for("!!document.getElementById('sc-in-email')")
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'nav-customer@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'NavCustomerPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("document.getElementById('sc-foot-status')?.dataset?.chatDisabled === '1'")
                    cust_view = await cdp.eval("""(() => ({
                      disabledAttr: document.getElementById('sc-input')?.disabled,
                      foot: document.getElementById('sc-foot-status')?.textContent?.trim() || '',
                      banner: document.getElementById('sc-chat-paused-banner')?.textContent || '',
                    }))()""")
                    self.assertTrue(cust_view["disabledAttr"])
                    self.assertNotEqual(cust_view["foot"], "Ready")
                    self.assertIn("disabled", cust_view["banner"].lower())
                finally:
                    await cdp.call("Network.clearBrowserCookies")
                    await self._close_tab(ws, cdp, tid)

                # 2. Disable active model -> Admin composer also locks cleanly
                st_m, _, _ = _http(
                    owner_http,
                    "PUT",
                    f"{self.site_base}/api/admin/models/symon-27b",
                    {"enabled": False, "note": "model audit"},
                )
                self.assertEqual(st_m, 200)
                ws, cdp, tid = await self._open_tab(f"{self.site_base}/symonchat/", 390, 844, True)
                try:
                    await cdp.wait_for("!!document.getElementById('sc-in-email')")
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'nav-owner@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'NavOwnerPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("document.getElementById('sc-foot-status')?.textContent?.trim() === 'Model Disabled'")
                    mod_off = await cdp.eval("""(() => ({
                      disabledAttr: document.getElementById('sc-input')?.disabled,
                      tone: document.getElementById('sc-foot-status')?.dataset?.chatTone || '',
                      banner: document.getElementById('sc-chat-paused-banner')?.textContent || '',
                    }))()""")
                    self.assertTrue(mod_off["disabledAttr"])
                    self.assertEqual(mod_off["tone"], "err")
                    self.assertIn("model disabled", mod_off["banner"].lower())
                finally:
                    await cdp.call("Network.clearBrowserCookies")
                    await self._close_tab(ws, cdp, tid)

            asyncio.run(run_disabled_audit())
        finally:
            _http(owner_http, "PUT", f"{self.site_base}/api/admin/models/symon-27b", {"enabled": True, "note": "restore"})
            _http(owner_http, "PUT", f"{self.site_base}/api/admin/settings/customer_chat_enabled", {"enabled": True, "note": "restore"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
