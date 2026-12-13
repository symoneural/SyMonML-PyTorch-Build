#!/usr/bin/env python3
"""Rerunnable headless Chromium checks for SyMoNeuRaL graphite UI, reviewed access,
and disposable customer wallet debit / 402 out-of-tokens enforcement.

Safety guarantees:
  - Runs strictly against temporary SQLite DBs in tempfile.mkdtemp().
  - Uses a CPU-only stubbed streaming model (tests/_stub_api_runner.py) with
    SYMON_AUTOLOAD=0 and CUDA_VISIBLE_DEVICES="" — never touches GPU, training,
    live models, live wallets, or Stripe.
  - Note: A stubbed stream does NOT prove Ben's live model works; that live-model
    check remains pending until cleared separately.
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


def _http_req(opener, method: str, url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", "ignore")
            try:
                return resp.status, json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                return resp.status, {"raw": raw[:300]}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "ignore")
        try:
            return exc.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:300]}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _CDPClient:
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
        res = await asyncio.wait_for(fut, timeout=15)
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


def _write_requests(events: list[dict]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for ev in events:
        if ev.get("method") == "Network.requestWillBeSent":
            req = ev["params"]["request"]
            if req["method"] in ("POST", "PUT", "PATCH", "DELETE"):
                out.append((req["method"], req["url"]))
    return out


def _network_statuses(events: list[dict], url_substring: str) -> list[int]:
    out: list[int] = []
    for ev in events:
        if ev.get("method") == "Network.responseReceived":
            resp = ev["params"]["response"]
            if url_substring in resp.get("url", ""):
                out.append(int(resp["status"]))
    return out


class GraphiteBrowserChecks(unittest.TestCase):
    """End-to-end headless Chromium suite against disposable API + portal + SQLite DBs."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.chromium_bin = _find_chromium()
        if not cls.chromium_bin:
            raise unittest.SkipTest("Chromium/Chrome binary not found on PATH.")
        try:
            import websockets  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"websockets package required for CDP checks: {exc}") from exc

        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="symon-graphite-test-"))
        cls.user_data = Path(tempfile.mkdtemp(prefix="symon-chromium-"))
        cls.dist_dir = cls.tmp_dir / "dist"
        vite_bin = REPO_ROOT / "portal" / "web" / "node_modules" / ".bin" / "vite"
        if vite_bin.is_file():
            build = subprocess.run(
                [str(vite_bin), "build", str(REPO_ROOT / "portal" / "web"), "--outDir", str(cls.dist_dir), "--emptyOutDir"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if build.returncode != 0:
                cls.tearDownClass()
                raise RuntimeError(f"Vite build failed:\n{build.stdout}\n{build.stderr}")
        else:
            cls.dist_dir = REPO_ROOT / "portal" / "web" / "dist"
        cls.auth_db = cls.tmp_dir / "auth.sqlite3"
        cls.billing_db = cls.tmp_dir / "billing.sqlite3"

        # Seed disposable accounts, fixture routes, and a small-balance wallet (20 tokens)
        cls.auth = AuthAccessHook(cls.auth_db)
        cls.billing = BillingLedgerHook(cls.billing_db)

        cls.owner = cls.auth.create_user("qa-owner@example.test", role="owner", password="QaOwnerPass!123")
        cls.customer = cls.auth.create_user("qa-customer@example.test", role="customer", password="QaCustomerPass!123")
        cls.member = cls.auth.create_user("qa-member@example.test", role="member", password="QaMemberPass!123")
        cls.wallet_user = cls.auth.create_user("qa-wallet@example.test", role="customer", password="QaWalletPass!123")
        cls.billing.credit_tokens(
            user_id=cls.wallet_user["id"],
            email=cls.wallet_user["email"],
            tokens=20,
            kind="admin_grant",
            note="qa-small-balance-fixture",
        )

        cls.r_learn = cls.auth.create_route(slug="/qa-learning", name="Learning fixture", is_public=False)
        cls.r_docs = cls.auth.create_route(slug="/qa-docs", name="Docs fixture", is_public=False)
        cls.r_temp = cls.auth.create_route(slug="/qa-temp", name="Temp fixture", is_public=False)
        cls.r_train = next(r for r in cls.auth.list_routes() if r["slug"] == "/symontraining")
        cls.auth.apply_user_route_access(
            cls.member["id"],
            [{"route_id": cls.r_learn["id"], "allowed": True, "expected_allowed": False}],
        )

        cls.api_port = _free_port()
        cls.portal_port = _free_port()
        cls.portal_offline_port = _free_port()
        cls.cdp_port = _free_port()
        cls.api_base = f"http://127.0.0.1:{cls.api_port}"
        cls.portal_base = f"http://127.0.0.1:{cls.portal_port}"
        cls.portal_offline_base = f"http://127.0.0.1:{cls.portal_offline_port}"

        api_env = os.environ.copy()
        api_env.update(
            API_PORT=str(cls.api_port),
            SYMON_AUTOLOAD="0",
            SYMON_REQUIRE_AUTH="1",
            SYMON_AUTH_DB=str(cls.auth_db),
            SYMON_BILLING_DB=str(cls.billing_db),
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

        portal_env = os.environ.copy()
        portal_env.update(
            PORTAL_HOST="127.0.0.1",
            PORTAL_PORT=str(cls.portal_port),
            PORTAL_API_UPSTREAM=cls.api_base,
            PORTAL_MCP_UPSTREAM="http://127.0.0.1:1",
            PORTAL_WEB_DIST_DIR=str(cls.dist_dir),
            SYMON_REQUIRE_AUTH="1",
        )
        cls.portal_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "portal" / "flask_app.py")],
            env=portal_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Second portal instance with unreachable upstream to verify offline/unauthed React UI layout
        offline_env = os.environ.copy()
        offline_env.update(
            PORTAL_HOST="127.0.0.1",
            PORTAL_PORT=str(cls.portal_offline_port),
            PORTAL_API_UPSTREAM="http://127.0.0.1:1",
            PORTAL_MCP_UPSTREAM="http://127.0.0.1:1",
            PORTAL_WEB_DIST_DIR=str(cls.dist_dir),
            SYMON_REQUIRE_AUTH="0",
        )
        cls.portal_offline_proc = subprocess.Popen(
            [sys.executable, str(REPO_ROOT / "portal" / "flask_app.py")],
            env=offline_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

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
                urllib.request.urlopen(f"{cls.portal_base}/", timeout=1).read()
                urllib.request.urlopen(f"{cls.portal_offline_base}/", timeout=1).read()
                urllib.request.urlopen(f"http://127.0.0.1:{cls.cdp_port}/json/version", timeout=1).read()
                return
            except Exception:
                time.sleep(0.15)
        cls.tearDownClass()
        raise RuntimeError("Disposable API, portal, or Chromium CDP failed to start.")

    @classmethod
    def tearDownClass(cls) -> None:
        for proc in (
            getattr(cls, "chrome_proc", None),
            getattr(cls, "portal_proc", None),
            getattr(cls, "portal_offline_proc", None),
            getattr(cls, "api_proc", None),
        ):
            if proc is None:
                continue
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
        if hasattr(cls, "tmp_dir"):
            shutil.rmtree(cls.tmp_dir, ignore_errors=True)
        if hasattr(cls, "user_data"):
            shutil.rmtree(cls.user_data, ignore_errors=True)

    async def _open_page(self, url: str, width: int = 1280, height: int = 900, mobile: bool = False):
        import websockets

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.cdp_port}/json/new?{urllib.parse.quote(url, safe=':/?=&')}",
            method="PUT",
        )
        info = json.loads(urllib.request.urlopen(req, timeout=5).read())
        ws = await websockets.connect(info["webSocketDebuggerUrl"], max_size=10_000_000)
        cdp = _CDPClient(ws)
        await cdp.call("Runtime.enable")
        await cdp.call("Network.enable")
        await cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
        )
        for _ in range(50):
            if await cdp.eval("document.readyState === 'complete'"):
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.35)
        return ws, cdp, info["id"]

    async def _close_page(self, ws, cdp: _CDPClient, tid: str) -> None:
        await cdp.close()
        await ws.close()
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{self.cdp_port}/json/close/{tid}", timeout=2).read()
        except Exception:
            pass

    def test_01_graphite_responsive_layout_and_controls(self) -> None:
        async def run() -> None:
            for width, height, mobile in ((320, 568, True), (390, 844, True), (1440, 900, False)):
                # Home React page + Apple-dark theme tokens
                ws, cdp, tid = await self._open_page(f"{self.portal_offline_base}/", width, height, mobile)
                try:
                    await cdp.wait_for("!!document.getElementById('btn-sc-send') && !!document.getElementById('btn-sc-plugins')")
                    home = await cdp.eval("""(() => {
                      const cs = getComputedStyle(document.body);
                      const root = getComputedStyle(document.documentElement);
                      const cta = document.getElementById('btn-sc-send');
                      return {
                        overflow: document.documentElement.scrollWidth - window.innerWidth,
                        bodyBg: cs.backgroundColor,
                        bodyBgImg: cs.backgroundImage,
                        varBg: root.getPropertyValue('--bg').trim(),
                        varAction: root.getPropertyValue('--action').trim(),
                        ctaBg: getComputedStyle(cta).backgroundColor,
                        ctaH: Math.round(cta.getBoundingClientRect().height),
                      };
                    })()""")
                    self.assertLessEqual(home["overflow"], 0, f"Home overflow at {width}px")
                    self.assertEqual(home["varBg"], "#171715")
                    self.assertEqual(home["varAction"], "#eceae4")
                    self.assertEqual(home["bodyBg"], "rgb(23, 23, 21)")
                    self.assertEqual(home["bodyBgImg"], "none")
                    self.assertEqual(home["ctaBg"], "rgb(236, 234, 228)")
                    self.assertGreaterEqual(home["ctaH"], 44)
                finally:
                    await self._close_page(ws, cdp, tid)

                # Signed-out /symonchat/ & /administration/ gates render cleanly without horizontal overflow
                for path, ready_cond in (
                    ("/symonchat/", "!!document.getElementById('sc-auth-view')"),
                    ("/administration/", "!!document.querySelector('form input[name=\"email\"]')"),
                ):
                    ws, cdp, tid = await self._open_page(f"{self.portal_offline_base}{path}", width, height, mobile)
                    try:
                        await cdp.wait_for(ready_cond)
                        ov = await cdp.eval("document.documentElement.scrollWidth - window.innerWidth")
                        self.assertLessEqual(ov, 0, f"{path} overflow at {width}px")
                    finally:
                        await self._close_page(ws, cdp, tid)

                # Signed-in SymonChat controls: Parameters popover + Plugin Picker localStorage (0 network)
                ws, cdp, tid = await self._open_page(f"{self.portal_base}/symonchat/", width, height, mobile)
                try:
                    await cdp.wait_for("!!document.getElementById('sc-in-email') || !!document.getElementById('sc-chat-view')")
                    signed_in = await cdp.eval("!!document.getElementById('sc-chat-view')")
                    if not signed_in:
                        await cdp.eval("""(() => {
                          const setVal = (el, val) => {
                            const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                            s.call(el, val);
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                          };
                          setVal(document.getElementById('sc-in-email'), 'qa-wallet@example.test');
                          setVal(document.getElementById('sc-in-pw'), 'QaWalletPass!123');
                          document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                        })()""")
                        await cdp.wait_for("!!document.getElementById('sc-chat-view')")
                    await cdp.eval("""(() => {
                      localStorage.removeItem('symonchat.plugin-directory.v1');
                      if (document.getElementById('btn-close-packs')) {
                        document.getElementById('btn-close-packs').click();
                      }
                    })()""")
                    await asyncio.sleep(0.15)
                    cdp.events.clear()
                    chat = await cdp.eval("""(() => {
                      const overflow = document.documentElement.scrollWidth - window.innerWidth;
                      const send = document.getElementById('btn-sc-send');
                      const plug = document.getElementById('btn-sc-plugins');
                      const sr = send.getBoundingClientRect();
                      const pr = plug.getBoundingClientRect();
                      return {
                        overflow,
                        sendInView: sr.right <= window.innerWidth + 1 && sr.bottom <= window.innerHeight + 1,
                        plugInView: pr.right <= window.innerWidth + 1 && pr.bottom <= window.innerHeight + 1,
                        sendH: Math.round(sr.height),
                        sendBg: getComputedStyle(send).backgroundColor,
                        welcomeBgImg: getComputedStyle(document.querySelector('.welcome-logo')).backgroundImage,
                      };
                    })()""")
                    await cdp.eval("document.getElementById('btn-settings').click()")
                    await cdp.wait_for("document.getElementById('settings-pop')?.classList.contains('open')")
                    opened = await cdp.eval("document.getElementById('settings-pop').classList.contains('open')")
                    await cdp.eval("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
                    await cdp.wait_for("!document.getElementById('settings-pop')?.classList.contains('open')")
                    closed_esc = await cdp.eval("!document.getElementById('settings-pop').classList.contains('open')")
                    await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                    await cdp.wait_for("!!document.getElementById('plus-open-connectors')")
                    await cdp.eval("document.getElementById('plus-open-connectors').click()")
                    await cdp.wait_for("!!document.getElementById('sc-plugins')?.open")
                    await cdp.eval("document.getElementById('sc-plugins-custom').click()")
                    await cdp.wait_for("!!document.getElementById('sc-plugin-name')")
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-plugin-name'), 'Fixture MCP');
                      setVal(document.getElementById('sc-plugin-url'), 'https://example.com/mcp');
                      document.getElementById('sc-plugins-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("JSON.parse(localStorage.getItem('symonchat.plugin-directory.v1') || '[]').length === 1")
                    saved_count = await cdp.eval("JSON.parse(localStorage.getItem('symonchat.plugin-directory.v1') || '[]').length")
                    await cdp.eval("document.querySelector('[data-plugin-scope=\"personal\"]')?.click()")
                    await cdp.wait_for("!!document.querySelector('#sc-plugins-list li button')")
                    await cdp.eval("""(() => {
                      document.querySelector('#sc-plugins-list li button')?.click();
                      document.getElementById('sc-plugins-close')?.click();
                    })()""")
                    await cdp.wait_for("JSON.parse(localStorage.getItem('symonchat.plugin-directory.v1') || '[]').length === 0")
                    after_remove_count = await cdp.eval("JSON.parse(localStorage.getItem('symonchat.plugin-directory.v1') || '[]').length")
                    await cdp.call("Network.clearBrowserCookies")
                    await asyncio.sleep(0.15)
                    plugin_reqs = [
                        ev["params"]["request"]["url"]
                        for ev in cdp.events
                        if ev.get("method") == "Network.requestWillBeSent" and "example.com" in ev["params"]["request"]["url"]
                    ]
                    self.assertLessEqual(chat["overflow"], 0, f"SymonChat overflow at {width}px")
                    self.assertTrue(chat["sendInView"] and chat["plugInView"])
                    self.assertEqual(chat["sendBg"], "rgb(236, 234, 228)")
                    self.assertEqual(chat["welcomeBgImg"], "none")
                    self.assertTrue(opened and closed_esc)
                    self.assertEqual(saved_count, 1)
                    self.assertEqual(after_remove_count, 0)
                    self.assertEqual(plugin_reqs, [])
                    if mobile:
                        self.assertGreaterEqual(chat["sendH"], 44)
                finally:
                    await self._close_page(ws, cdp, tid)

        asyncio.run(run())

    def test_02_reviewed_account_access_and_route_settings(self) -> None:
        owner_jar = http.cookiejar.CookieJar()
        owner_http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(owner_jar))
        st, _ = _http_req(
            owner_http,
            "POST",
            f"{self.api_base}/api/auth/login",
            {"email": "qa-owner@example.test", "password": "QaOwnerPass!123"},
        )
        self.assertEqual(st, 200)

        cust_jar = http.cookiejar.CookieJar()
        cust_http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cust_jar), _NoRedirect())
        st, _ = _http_req(
            cust_http,
            "POST",
            f"{self.portal_base}/api/auth/login",
            {"email": "qa-customer@example.test", "password": "QaCustomerPass!123"},
        )
        self.assertEqual(st, 200)
        anon_http = urllib.request.build_opener(_NoRedirect())

        # Batch apply grant for /qa-learning -> 200 & customer enforcement
        st_grant, grant_res = _http_req(
            owner_http,
            "PUT",
            f"{self.api_base}/api/admin/access/apply",
            {
                "user_id": self.customer["id"],
                "changes": [{"route_id": self.r_learn["id"], "allowed": True, "expected_allowed": False}],
            },
        )
        self.assertEqual(st_grant, 200)
        self.assertTrue(grant_res.get("ok"))

        st_l, body_l = _http_req(cust_http, "GET", f"{self.portal_base}/api/auth/check?route=/qa-learning")
        st_t, _ = _http_req(cust_http, "GET", f"{self.portal_base}/api/auth/check?route=/symontraining")
        st_a, _ = _http_req(cust_http, "GET", f"{self.portal_base}/api/auth/check?route=/administration")
        st_pt, _ = _http_req(cust_http, "GET", f"{self.portal_base}/symontraining/")
        self.assertEqual((st_l, body_l.get("allowed"), st_t, st_a, st_pt), (200, True, 403, 403, 403))

        # Stale grant -> 409 Conflict, atomic rollback (no partial grant on /qa-temp)
        self.assertEqual(
            _http_req(
                owner_http,
                "PUT",
                f"{self.api_base}/api/admin/access",
                {"user_id": self.customer["id"], "route_id": self.r_docs["id"], "allowed": True},
            )[0],
            200,
        )
        st_409, _ = _http_req(
            owner_http,
            "PUT",
            f"{self.api_base}/api/admin/access/apply",
            {
                "user_id": self.customer["id"],
                "changes": [
                    {"route_id": self.r_temp["id"], "allowed": True, "expected_allowed": False},
                    {"route_id": self.r_docs["id"], "allowed": True, "expected_allowed": False},
                ],
            },
        )
        self.assertEqual(st_409, 409)
        self.assertEqual(_http_req(cust_http, "GET", f"{self.portal_base}/api/auth/check?route=/qa-temp")[0], 403)

        # Atomic rejection when one of two grants is policy-locked public -> 400, no partial save
        self.assertEqual(
            _http_req(owner_http, "PATCH", f"{self.api_base}/api/admin/routes/{self.r_learn['id']}", {"is_public": True})[0],
            200,
        )
        st_400, _ = _http_req(
            owner_http,
            "PUT",
            f"{self.api_base}/api/admin/access/apply",
            {
                "user_id": self.customer["id"],
                "changes": [
                    {"route_id": self.r_temp["id"], "allowed": True, "expected_allowed": False},
                    {"route_id": self.r_learn["id"], "allowed": False, "expected_allowed": True},
                ],
            },
        )
        self.assertEqual(st_400, 400)
        self.assertEqual(_http_req(cust_http, "GET", f"{self.portal_base}/api/auth/check?route=/qa-temp")[0], 403)
        _http_req(owner_http, "PATCH", f"{self.api_base}/api/admin/routes/{self.r_learn['id']}", {"is_public": False})

        # Built-in /symontraining cannot be flipped public or deleted via API
        self.assertEqual(
            _http_req(owner_http, "PATCH", f"{self.api_base}/api/admin/routes/{self.r_train['id']}", {"is_public": True})[0],
            400,
        )
        self.assertEqual(
            _http_req(owner_http, "DELETE", f"{self.api_base}/api/admin/routes/{self.r_train['id']}")[0],
            400,
        )

        # React /administration/routes/ UI: owner signs in, toggles /qa-temp public -> protected
        async def run() -> None:
            ws, cdp, tid = await self._open_page(f"{self.portal_base}/administration/routes/")
            try:
                await cdp.call("Network.clearBrowserCookies")
                await cdp.call("Page.reload")
                await cdp.wait_for("!!document.querySelector('form input[name=\"email\"]')")
                await cdp.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.querySelector('input[name=\"email\"]'), 'qa-owner@example.test');
                  setVal(document.querySelector('input[name=\"password\"]'), 'QaOwnerPass!123');
                  document.querySelector('form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp.wait_for("[...document.querySelectorAll('.admin-row')].some(r => r.textContent.includes('/qa-temp'))")

                # Make Public via React button
                await cdp.eval("""(() => {
                  const row = [...document.querySelectorAll('.admin-row')].find(r => r.textContent.includes('/qa-temp'));
                  row.querySelector('button').click();
                })()""")
                await cdp.wait_for("[...document.querySelectorAll('.admin-row')].find(r => r.textContent.includes('/qa-temp'))?.textContent.includes('Protect')")
                self.assertEqual(_http_req(anon_http, "GET", f"{self.portal_base}/api/auth/check?route=/qa-temp")[0], 200)

                # Make Protected via React button
                await cdp.eval("""(() => {
                  const row = [...document.querySelectorAll('.admin-row')].find(r => r.textContent.includes('/qa-temp'));
                  row.querySelector('button').click();
                })()""")
                await cdp.wait_for("[...document.querySelectorAll('.admin-row')].find(r => r.textContent.includes('/qa-temp'))?.textContent.includes('Make Public')")
                self.assertEqual(_http_req(anon_http, "GET", f"{self.portal_base}/api/auth/check?route=/qa-temp")[0], 401)
            finally:
                await self._close_page(ws, cdp, tid)

            # Member launch links / access check (qa-member)
            memb_jar = http.cookiejar.CookieJar()
            memb_http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(memb_jar), _NoRedirect())
            self.assertEqual(
                _http_req(
                    memb_http,
                    "POST",
                    f"{self.portal_base}/api/auth/login",
                    {"email": "qa-member@example.test", "password": "QaMemberPass!123"},
                )[0],
                200,
            )
            st_m_auth, m_status = _http_req(memb_http, "GET", f"{self.portal_base}/api/auth/status")
            self.assertEqual(st_m_auth, 200)
            slugs = [r["slug"] for r in m_status["user"].get("accessible_routes", [])]
            self.assertIn("/qa-learning", slugs)
            self.assertNotIn("/symontraining", slugs)

        asyncio.run(run())

    def test_03_stubbed_stream_wallet_debit_zero_and_402_ui(self) -> None:
        """Prove on a disposable customer wallet (20 tokens) with a stubbed streaming model:
          1. Completed streamed response records exactly 1 debit (-20) and reaches balance 0.
          2. Next request returns HTTP 402 and displays the out-of-tokens UI.
        Note: Ben's live model check remains PENDING (stubbed stream is not live-model proof).
        """
        wallet_jar = http.cookiejar.CookieJar()
        wallet_http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(wallet_jar))
        st, _ = _http_req(
            wallet_http,
            "POST",
            f"{self.portal_base}/api/auth/login",
            {"email": "qa-wallet@example.test", "password": "QaWalletPass!123"},
        )
        self.assertEqual(st, 200)

        # Verify starting balance = 20, 0 usage debits
        st, bal0 = _http_req(wallet_http, "GET", f"{self.portal_base}/symonchat/api/billing/balance")
        self.assertEqual(st, 200)
        self.assertEqual(bal0["balance_tokens"], 20)
        self.assertEqual(bal0["lifetime_spent"], 0)
        self.assertEqual([e for e in bal0["ledger"] if e["kind"] == "chat_usage"], [])

        async def run() -> None:
            # Tab 1: sign in as qa-wallet@example.test on /symonchat/
            ws1, cdp1, tid1 = await self._open_page(f"{self.portal_base}/symonchat/", 390, 844, True)
            ws2 = cdp2 = tid2 = None
            try:
                await cdp1.call("Network.clearBrowserCookies")
                await cdp1.eval("localStorage.clear()")
                await cdp1.call("Page.reload")
                await cdp1.wait_for("!!document.getElementById('sc-in-email')")
                await cdp1.eval("""(() => {
                  const setVal = (el, val) => {
                    const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                  };
                  setVal(document.getElementById('sc-in-email'), 'qa-wallet@example.test');
                  setVal(document.getElementById('sc-in-pw'), 'QaWalletPass!123');
                  document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                })()""")
                await cdp1.wait_for("document.getElementById('sc-balance-pill')?.textContent?.trim() === '20 tok'")
                self.assertEqual(await cdp1.eval("document.getElementById('sc-balance-pill').textContent.trim()"), "20 tok")
                self.assertEqual(
                    await cdp1.eval("getComputedStyle(document.getElementById('sc-zero-banner')).display"),
                    "none",
                )

                # Open Tab 2 BEFORE balance hits 0 so it holds a stale positive walletState (20 tok)
                # and will genuinely issue POST /v1/chat/completions to hit the real server-side 402 path.
                ws2, cdp2, tid2 = await self._open_page(f"{self.portal_base}/symonchat/", 390, 844, True)
                await cdp2.wait_for("document.getElementById('sc-balance-pill')?.textContent?.trim() === '20 tok'")
                self.assertEqual(await cdp2.eval("document.getElementById('sc-balance-pill').textContent.trim()"), "20 tok")

                # Tab 1: send first prompt -> stubbed stream completes, debits 20 -> balance reaches 0
                cdp1.events.clear()
                await cdp1.eval("""(() => {
                  const inp = document.getElementById('sc-input');
                  const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                  s.call(inp, 'Hello stubbed stream');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await asyncio.sleep(0.1)
                await cdp1.eval("document.getElementById('btn-sc-send').click()")
                await cdp1.wait_for(
                    "document.querySelector('#sc-log .asst-body')?.textContent?.includes('Stubbed stream reply.') && document.getElementById('sc-balance-pill')?.textContent?.trim() === '0 tok'"
                )

                tab1_state = await cdp1.eval("""(() => ({
                  reply: document.querySelector('#sc-log .asst-body')?.textContent?.trim() || '',
                  meta: document.querySelector('#sc-log .asst-meta')?.textContent?.trim() || '',
                  balancePill: document.getElementById('sc-balance-pill').textContent.trim(),
                  zeroBannerDisplay: getComputedStyle(document.getElementById('sc-zero-banner')).display,
                  zeroBannerText: document.getElementById('sc-zero-banner').textContent.trim(),
                }))()""")
                self.assertIn("Stubbed stream reply.", tab1_state["reply"])
                self.assertIn("20 tok", tab1_state["meta"])
                self.assertIn("0 left", tab1_state["meta"])
                self.assertEqual(tab1_state["balancePill"], "0 tok")
                self.assertNotEqual(tab1_state["zeroBannerDisplay"], "none")
                self.assertIn("0 tokens", tab1_state["zeroBannerText"])
                self.assertEqual(_network_statuses(cdp1.events, "/v1/chat/completions"), [200])

                # Server ledger check: exactly 1 debit (-20), balance == 0
                st, bal1 = _http_req(wallet_http, "GET", f"{self.portal_base}/symonchat/api/billing/balance")
                self.assertEqual((st, bal1["balance_tokens"], bal1["lifetime_spent"]), (200, 0, 20))
                usage_entries = [e for e in bal1["ledger"] if e["kind"] == "chat_usage"]
                self.assertEqual(len(usage_entries), 1)
                self.assertEqual(usage_entries[0]["delta_tokens"], -20)
                self.assertEqual(usage_entries[0]["balance_after"], 0)
                self.assertEqual(usage_entries[0]["note"], "stream:stub-stream-fixture")

                # Direct server check on next request: HTTP 402
                st_402, body_402 = _http_req(
                    wallet_http,
                    "POST",
                    f"{self.portal_base}/symonchat/v1/chat/completions",
                    {"messages": [{"role": "user", "content": "Second prompt"}], "stream": True},
                )
                self.assertEqual(st_402, 402)
                self.assertIn("Insufficient SymonChat tokens", body_402.get("detail", ""))

                # Tab 1 UI check at 0 balance: closing any auto-opened packs modal then trying to send opens #modal-packs.open
                await cdp1.eval("document.getElementById('btn-close-packs')?.click()")
                await asyncio.sleep(0.1)
                await cdp1.eval("""(() => {
                  const inp = document.getElementById('sc-input');
                  const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                  s.call(inp, 'Try again at zero');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await asyncio.sleep(0.1)
                await cdp1.eval("document.getElementById('btn-sc-send').click()")
                await asyncio.sleep(0.25)
                self.assertTrue(await cdp1.eval("document.getElementById('modal-packs').classList.contains('open')"))

                # Tab 2 (stale positive balance in UI): submits -> hits real server 402 -> renders out-of-tokens UI + opens packs modal
                cdp2.events.clear()
                await cdp2.eval("""(() => {
                  const inp = document.getElementById('sc-input');
                  const s = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                  s.call(inp, 'Second request hitting server 402');
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                })()""")
                await asyncio.sleep(0.1)
                await cdp2.eval("document.getElementById('btn-sc-send').click()")
                await cdp2.wait_for("document.getElementById('modal-packs')?.classList.contains('open') && document.querySelector('#sc-log .asst-body')?.textContent?.includes('Out of SymonChat tokens')")
                await asyncio.sleep(0.15)

                tab2_state = await cdp2.eval("""(() => ({
                  asstText: document.querySelector('#sc-log .asst-body')?.textContent?.trim() || '',
                  metaText: document.querySelector('#sc-log .asst-meta span')?.textContent?.trim() || '',
                  packsModalOpen: document.getElementById('modal-packs').classList.contains('open'),
                }))()""")
                self.assertEqual(_network_statuses(cdp2.events, "/v1/chat/completions"), [402])
                self.assertIn("Out of SymonChat tokens", tab2_state["asstText"])
                self.assertEqual(tab2_state["metaText"], "0 tokens")
                self.assertTrue(tab2_state["packsModalOpen"])

                # Confirm ledger STILL has exactly 1 usage debit and balance remains 0
                st, bal2 = _http_req(wallet_http, "GET", f"{self.portal_base}/symonchat/api/billing/balance")
                self.assertEqual((st, bal2["balance_tokens"], bal2["lifetime_spent"]), (200, 0, 20))
                self.assertEqual(len([e for e in bal2["ledger"] if e["kind"] == "chat_usage"]), 1)
            finally:
                if ws2 is not None and cdp2 is not None and tid2 is not None:
                    await self._close_page(ws2, cdp2, tid2)
                await self._close_page(ws1, cdp1, tid1)

        asyncio.run(run())

    def test_06_sigil_preview_collapsed_code_and_mobile_composer_ergonomics(self) -> None:
        async def run() -> None:
            ws, cdp, tid = await self._open_page(f"{self.portal_base}/symonchat/", 390, 844, True)
            try:
                await cdp.wait_for("!!document.getElementById('sc-in-email') || !!document.getElementById('sc-chat-view')")
                if not await cdp.eval("!!document.getElementById('sc-chat-view')"):
                    await cdp.eval("""(() => {
                      const setVal = (el, val) => {
                        const s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                      };
                      setVal(document.getElementById('sc-in-email'), 'qa-wallet@example.test');
                      setVal(document.getElementById('sc-in-pw'), 'QaWalletPass!123');
                      document.getElementById('sc-signin-form').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
                    })()""")
                    await cdp.wait_for("!!document.getElementById('sc-chat-view')")

                # Seed a Sigil SVG turn cleanly without hitting GPU
                await cdp.eval("""(() => {
                  const key = 'symonchat_convs_v2_qa-wallet@example.test';
                  const svg = '<svg viewBox="0 0 256 256" width="256" height="256"><circle cx="128" cy="128" r="96" fill="#171715" stroke="#2dbe60" stroke-width="8"/></svg>';
                  const convs = [{
                    id: 'c_qa_sigil_1',
                    title: 'Symoji Test',
                    messages: [
                      { role: 'user', content: 'Draw a green emblem sticker' },
                      { role: 'assistant', content: '```svg\\n' + svg + '\\n```', meta: '120 tok' },
                    ],
                  }];
                  localStorage.setItem(key, JSON.stringify(convs));
                  location.reload();
                })()""")
                await cdp.wait_for("!!document.querySelector('.conv-item')")
                await cdp.eval("document.querySelector('.conv-item').click()")
                await cdp.wait_for("!!document.querySelector('.sigil-card .sigil-inline-frame img')")

                sigil_and_mob = await cdp.eval("""(() => {
                  const img = document.querySelector('.sigil-card .sigil-inline-frame img');
                  const hasPreBefore = !!document.querySelector('.sigil-card pre.code-pre');
                  const cardBtns = [...document.querySelectorAll('.sigil-card .code-card-btn')];
                  const sendRect = document.getElementById('btn-sc-send').getBoundingClientRect();
                  const plugRect = document.getElementById('btn-sc-plugins').getBoundingClientRect();
                  return {
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                    imgComplete: Boolean(img && img.complete && img.naturalWidth > 0),
                    hasPreBefore,
                    btnMinH: cardBtns.length ? Math.min(...cardBtns.map(b => Math.round(b.getBoundingClientRect().height))) : 0,
                    welcomeChipsCount: document.querySelectorAll('.welcome-chip, .welcome-starter-card').length,
                    modeBarsCount: document.querySelectorAll('.composer-mode-bar, [data-studio-mode]').length,
                    reasonButtonsCount: document.querySelectorAll('#btn-reasoning-toggle, .effort-pill-btn').length,
                    sendH: Math.round(sendRect.height),
                    plugH: Math.round(plugRect.height),
                  };
                })()""")

                self.assertLessEqual(sigil_and_mob["overflow"], 0)
                self.assertTrue(sigil_and_mob["imgComplete"], "Sigil SVG blob preview must load (CSP must allow blob:)")
                self.assertFalse(sigil_and_mob["hasPreBefore"], "Raw SVG XML must be collapsed by default in Sigil cards")
                self.assertGreaterEqual(sigil_and_mob["btnMinH"], 32)
                self.assertEqual(sigil_and_mob["welcomeChipsCount"], 0, "Suggestion cards must be completely removed")
                self.assertEqual(sigil_and_mob["modeBarsCount"], 0, "Chat/Code/Sigils/Image mode bar must be removed")
                self.assertEqual(sigil_and_mob["reasonButtonsCount"], 0, "Reason toggle and effort pills must be removed")
                self.assertGreaterEqual(sigil_and_mob["sendH"], 44)
                self.assertGreaterEqual(sigil_and_mob["plugH"], 40)

                # Unified + button opens Attach Photo / Attach File / Connectors & Tools / Suggest menu cleanly
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")
                await cdp.wait_for("!!document.getElementById('sc-plus-menu')")
                plus_items = await cdp.eval("""({
                  photo: !!document.getElementById('plus-attach-photo'),
                  file: !!document.getElementById('plus-attach-file'),
                  connectors: !!document.getElementById('plus-open-connectors'),
                  suggest: !!document.getElementById('plus-start-suggest'),
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                })""")
                self.assertTrue(plus_items["photo"])
                self.assertTrue(plus_items["file"])
                self.assertTrue(plus_items["connectors"])
                self.assertTrue(plus_items["suggest"])
                self.assertLessEqual(plus_items["overflow"], 0)
                await cdp.eval("document.getElementById('btn-sc-plugins').click()")

                # Clicking Code toggle reveals source; clicking Open in Canvas opens drawer cleanly
                await cdp.eval("""(() => {
                  const codeToggle = document.querySelector('.sigil-card .code-card-btn[aria-label="View SVG source"]');
                  codeToggle?.click();
                })()""")
                await cdp.wait_for("!!document.querySelector('.sigil-card pre.code-pre')")
                await cdp.eval("""(() => {
                  const canvasBtn = document.querySelector('.sigil-card .code-card-btn[aria-label="Open in Canvas"]');
                  canvasBtn?.click();
                })()""")
                await cdp.wait_for("!!document.getElementById('sc-artifact-pane')")
                self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth - window.innerWidth"), 0)
            finally:
                await self._close_page(ws, cdp, tid)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main(verbosity=2)
