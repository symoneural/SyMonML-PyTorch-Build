"""Comprehensive Symon Portal E2E matrix: Account A vs B, revocation while open,
deep links, expired session, keyboard/a11y, mobile/landscape/zoom/3G slow network,
bundle isolation, and cold/warm client vs in-process API latency benchmarks.

Runs strictly against disposable SQLite DBs, disposable Vite bundle, and loopback ports.
Distinguishes headless Chromium desktop + mobile-viewport emulation from physical
iPhone Safari / Android Chrome devices (documented separately in SYMON-PORTAL-CONTRACTS.md).
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import http.client
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import uvicorn
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import dependencies
from engine.api.hooks.auth_hook import SYSTEM_ACTOR, AuthAccessHook, SESSION_COOKIE_NAME
from engine.api.hooks.billing_hook import BillingLedgerHook
from engine.api.routes import app_gateway, app_portal, apps as app_routes, auth_and_access
from engine.app import apps_status
from tests._browser_harness import (
    build_vite_bundle,
    close_cdp_page,
    find_chromium,
    free_port,
    launch_headless_chromium,
    open_cdp_page,
    terminate_procs,
    wait_for_endpoints,
)

CARDS_JS = "Array.from(document.querySelectorAll('.sp-app-card'), el => el.dataset.appId)"


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _full_portal_api(auth: AuthAccessHook, billing: BillingLedgerHook) -> FastAPI:
    rt = SimpleNamespace(
        auth_hook=auth,
        billing_hook=billing,
        ADMIN_TOKEN="",
        REQUIRE_AUTH_ENV=True,
        _customer_chat_enabled=lambda: True,
        _customer_chat_status_payload=lambda: {
            "ok": True,
            "customer_chat_enabled": True,
            "customer_chat_available": True,
            "backend_ready": True,
            "active_model_label": "Symon 27B (fixture)",
        },
        feedback_hook=None,
        apps_status=apps_status,
    )
    rt._extract_session_user = partial(dependencies.extract_session_user, rt)
    rt._client_ip_from_request = dependencies.client_ip_from_request
    rt._check_login_rate_limit = partial(dependencies.check_login_rate_limit, rt)
    rt._record_login_result = partial(dependencies.record_login_result, rt)
    vars(rt).update(dependencies.make_auth_dependencies(rt))
    api = FastAPI()
    dependencies.register_security_middleware(api, rt, [])
    api.include_router(auth_and_access.build_router(rt))
    api.include_router(app_portal.build_router(rt))
    api.include_router(app_gateway.build_router(rt))
    api.get("/api/billing/balance")(lambda: {"balance_tokens": 500, "unlimited": False, "subscription": None})
    api.get("/api/billing/packs")(lambda: {"ok": True, "packs": [], "stripe": {"mode": "test"}})
    api.get("/api/chat/status")(rt._customer_chat_status_payload)
    api.get("/api/admin/billing/summary")(lambda: {"wallets": []})
    api.include_router(app_routes.build_router(rt))
    return api


class SymonPortalE2EMatrix(unittest.TestCase):
    def setUp(self) -> None:
        browser = os.getenv("SYMON_TEST_BROWSER") or find_chromium()
        if not browser:
            self.skipTest("Chromium is required for E2E browser matrix")
        tmp = tempfile.TemporaryDirectory(prefix="symon_portal_matrix_")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        built, self.dist, msg = build_vite_bundle(ROOT, self.root / "dist")
        if not built:
            self.skipTest(msg)

        pool = self.root / "browser-pool.json"
        pool.write_text(
            json.dumps([
                {
                    "id": "notes",
                    "name": "Notes",
                    "description": "Write and organize private notes.",
                    "upstream": "http://127.0.0.1:1",
                    "capabilities": ["docs", "browser-hosted"],
                }
            ]),
            encoding="utf-8",
        )
        self.enterContext(
            patch.dict(
                os.environ,
                SYMON_BROWSER_POOL=str(pool),
                SYMON_PORTAL_ENFORCE_LOCAL_GRANTS="1",
            )
        )
        self.auth = AuthAccessHook(self.root / "auth.sqlite")
        self.billing = BillingLedgerHook(self.root / "billing.sqlite")

        self.tok_a, self.user_a = self.auth.register_customer("usera@example.test", "fixture-pass-a")
        self.tok_b, self.user_b = self.auth.register_customer("userb@example.test", "fixture-pass-b")
        self.tok_dis, self.user_dis = self.auth.register_customer("disabled@example.test", "fixture-pass-d")
        self.auth.update_user(self.user_dis["id"], actor=SYSTEM_ACTOR, active=False)

        for u in (self.user_a, self.user_b):
            self.billing.credit_tokens(user_id=u["id"], email=u["email"], tokens=50, kind="manual_credit", note="fixture")

        self.r_calc = self.auth.create_route(slug="/ravencalc", name="RavenCalc")
        self.r_notes = self.auth.create_route(slug="/apps/notes", name="Notes")
        # Account A gets RavenCalc + Notes (+ default SymonChat). Account B gets ONLY default SymonChat.
        self.auth.set_user_route_access(self.user_a["id"], self.r_calc["id"], True)
        self.auth.set_user_route_access(self.user_a["id"], self.r_notes["id"], True)

        self.api_port = free_port()
        api = _full_portal_api(self.auth, self.billing)
        server = uvicorn.Server(
            uvicorn.Config(api, host="127.0.0.1", port=self.api_port, log_level="error", loop="asyncio")
        )
        t = threading.Thread(target=server.run, daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(setattr, server, "should_exit", True)
        upstream = f"http://127.0.0.1:{self.api_port}"
        wait_for_endpoints([upstream + "/api/auth/me"])

        self.portal_port = free_port()
        self.url = f"http://127.0.0.1:{self.portal_port}"
        flask_env = dict(
            os.environ,
            PORTAL_HOST="127.0.0.1",
            PORTAL_PORT=str(self.portal_port),
            PORTAL_WEB_DIST_DIR=str(self.dist),
            PORTAL_API_UPSTREAM=upstream,
            PORTAL_MCP_UPSTREAM=upstream,
            SYMON_REQUIRE_AUTH="1",
            SYMON_PORTAL_ENFORCE_LOCAL_GRANTS="1",
        )
        flask = subprocess.Popen([sys.executable, str(ROOT / "portal" / "flask_app.py")], env=flask_env)
        self.addCleanup(terminate_procs, flask)
        wait_for_endpoints([self.url + "/api/auth/me", self.url + "/apps/"])

        self.devtools = free_port()
        with patch.dict(os.environ, HOME=str(self.root), XDG_CONFIG_HOME=str(self.root / "cfg")):
            chrome = launch_headless_chromium(browser, self.devtools, self.root / "profile")
        self.addCleanup(terminate_procs, chrome)
        wait_for_endpoints([f"http://127.0.0.1:{self.devtools}/json/version"])

    def _http_call(self, method: str, path: str, token: str | None = None, body: dict | None = None) -> tuple[int, bytes, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.portal_port, timeout=5)
        headers: dict[str, str] = {"Host": f"127.0.0.1:{self.portal_port}"}
        if token:
            headers["Cookie"] = f"{SESSION_COOKIE_NAME}={token}"
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Origin"] = self.url
        try:
            conn.request(method, path, body=raw, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, data, dict(resp.getheaders())
        finally:
            conn.close()

    async def _browser_sign_in(self, cdp, email: str, password: str, start_url: str, expect_path: str) -> None:
        await cdp.call("Network.clearBrowserCookies")
        await cdp.call("Page.navigate", {"url": start_url})
        await cdp.wait_for("!!document.querySelector('#sc-signin-form')")
        for sel, val in (("#sc-in-email", email), ("#sc-in-pw", password)):
            await cdp.eval(f"document.querySelector('{sel}').focus()")
            await cdp.call("Input.insertText", {"text": val})
        await cdp.eval("document.querySelector('#sc-signin-form').requestSubmit()")
        await cdp.wait_for(f"location.pathname === '{expect_path}'", timeout=10.0)

    def test_multi_account_a_b_isolation_deep_links_revocation_a11y_mobile_and_perf(self) -> None:
        perf_report: dict[str, object] = {
            "environment": {
                "browser": "headless-chromium (desktop + mobile viewport/touch/3G emulation)",
                "physical_devices_tested": False,
                "physical_device_gaps": ["iPhone Safari", "Android Chrome"],
                "second_host_tested": False,
                "enforced_local_grants": True,
            },
            "bundle_isolation": {},
            "client_timings_ms": {},
            "api_http_latency_ms": {},
        }

        # 1. Server-side HTTP checks across Account A, Account B, Anonymous, Disabled
        rc_body = {"operation": "differentiate", "expression": "x**3", "variable": "x"}
        # Anonymous denied everywhere
        self.assertEqual(self._http_call("GET", "/api/apps/catalog")[0], 401)
        self.assertEqual(self._http_call("POST", "/api/ravencalc/compute", body=rc_body)[0], 401)
        st_legacy_rc, _, h_legacy_rc = self._http_call("GET", "/ravencalc/")
        self.assertEqual(st_legacy_rc, 301)
        self.assertEqual(h_legacy_rc.get("Location", ""), "/calculate/")
        st_anon_rc, _, h_anon_rc = self._http_call("GET", "/calculate/")
        self.assertEqual(st_anon_rc, 302)
        self.assertEqual(h_anon_rc.get("Location", ""), "/symonchat/?auth=signin&next=/calculate/")

        # Disabled user denied everywhere
        self.assertEqual(self._http_call("GET", "/api/apps/catalog", self.tok_dis)[0], 401)
        self.assertEqual(self._http_call("POST", "/api/ravencalc/compute", self.tok_dis, body=rc_body)[0], 401)

        # Account B (no /ravencalc grant) denied direct URL & API with 0 tokens charged
        self.assertEqual(self._http_call("GET", "/calculate/", self.tok_b)[0], 403)
        self.assertEqual(self._http_call("POST", "/api/ravencalc/compute", self.tok_b, body=rc_body)[0], 403)
        self.assertEqual(self.billing.get_wallet(self.user_b["id"])["balance_tokens"], 50)

        # Account A (granted /ravencalc) succeeds on direct URL & API
        self.assertEqual(self._http_call("GET", "/calculate/", self.tok_a)[0], 200)
        st_a, data_a, _ = self._http_call("POST", "/api/ravencalc/compute", self.tok_a, body=rc_body)
        self.assertEqual(st_a, 200, data_a)
        self.assertEqual(self.billing.get_wallet(self.user_a["id"])["balance_tokens"], 49)

        # 2. Full Real Chromium Browser Matrix (Account A, Account B, keyboard, rotation, zoom, 3G, cold/warm perf)
        async def _run_browser() -> None:
            ws, cdp, tid = await open_cdp_page(self.devtools, self.url + "/apps/ravencalc", 1366, 850)
            try:
                # Anonymous deep link /apps/ravencalc -> redirected to sign-in preserving ?next=/apps/ravencalc
                await cdp.wait_for("!!document.querySelector('#sc-signin-form')")
                self.assertEqual(await cdp.eval("new URLSearchParams(location.search).get('next')"), "/apps/ravencalc")

                # Sign in as Account A -> deep link auto-launches /calculate/!
                for sel, val in (("#sc-in-email", "usera@example.test"), ("#sc-in-pw", "fixture-pass-a")):
                    await cdp.eval(f"document.querySelector('{sel}').focus()")
                    await cdp.call("Input.insertText", {"text": val})
                await cdp.eval("document.querySelector('#sc-signin-form').requestSubmit()")
                await cdp.wait_for("location.pathname === '/calculate/' && !!document.querySelector('#rc-standalone-shell')", timeout=12.0)

                # Verify the sidebar takes RavenCalc back to Symon Portal (the top-bar duplicate was removed)
                await cdp.wait_for("!!document.querySelector('.drawer-item[data-nav-id=apps]')")
                await cdp.eval("document.querySelector('.drawer-item[data-nav-id=apps]').click()")
                await cdp.wait_for(f"location.pathname === '/apps/' && {CARDS_JS}.length === 3")
                self.assertCountEqual(await cdp.eval(CARDS_JS), ["symonchat", "ravencalc", "notes"])

                # Bundle isolation measurement: cold reload /apps/ vs cold reload /symonchat/
                await cdp.call("Network.clearBrowserCache")
                cdp.events.clear()
                t0 = time.perf_counter()
                await cdp.call("Page.reload", {"ignoreCache": True})
                await cdp.wait_for(f"location.pathname === '/apps/' && {CARDS_JS}.length === 3")
                cold_apps_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                apps_chunks = [
                    e["params"]["response"]["url"].split("/")[-1]
                    for e in cdp.events
                    if e["method"] == "Network.responseReceived"
                    and "/assets/" in e["params"]["response"]["url"]
                ]
                apps_bytes = sum(
                    int(e["params"].get("encodedDataLength") or 0)
                    for e in cdp.events
                    if e["method"] == "Network.loadingFinished"
                )
                self.assertFalse(
                    any("SymonChatPage" in c for c in apps_chunks),
                    f"/apps/ unexpectedly loaded chat chunk: {apps_chunks}",
                )

                # Warm /apps/ timings (n=5)
                warm_apps = []
                for _ in range(5):
                    t0 = time.perf_counter()
                    await cdp.call("Page.reload", {"ignoreCache": False})
                    await cdp.wait_for(f"location.pathname === '/apps/' && {CARDS_JS}.length === 3")
                    warm_apps.append(round((time.perf_counter() - t0) * 1000.0, 1))

                # Keyboard accessibility + Enter launch on RavenCalc card
                a11y_ok = await cdp.eval("""(() => {
                    const main = document.querySelector('main.sp-library');
                    const h1 = document.querySelector('h1');
                    const search = document.querySelector('input[aria-label="Search apps"]');
                    const refresh = document.querySelector('button[aria-label="Refresh apps"]');
                    return Boolean(main && h1 && search && refresh);
                })()""")
                self.assertTrue(a11y_ok)
                await cdp.eval("document.querySelector('.sp-app-card[data-app-id=ravencalc]').focus()")
                await cdp.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13})
                await cdp.call("Input.dispatchKeyEvent", {"type": "char", "text": "\r", "unmodifiedText": "\r"})
                await cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13})
                await cdp.wait_for("location.pathname === '/calculate/' && !!document.querySelector('#rc-standalone-shell')")

                # Responsive + Landscape rotation (844x390) + 200% zoom + Safe-area check inside RavenCalc
                for w, h, mob, zoom in (
                    (390, 844, True, 1.0),
                    (844, 390, True, 1.0),
                    (768, 1024, True, 1.0),
                    (1366, 850, False, 2.0),
                ):
                    await cdp.call("Emulation.setDeviceMetricsOverride", {
                        "width": w, "height": h, "deviceScaleFactor": 2 if mob else 1, "mobile": mob,
                    })
                    await cdp.eval(f"document.documentElement.style.zoom = '{zoom}'")
                    await asyncio.sleep(0.15)
                    sw = await cdp.eval("document.documentElement.scrollWidth")
                    iw = await cdp.eval("window.innerWidth")
                    self.assertLessEqual(sw, iw + 2, f"RavenCalc overflow at {w}x{h} zoom={zoom}: {sw} > {iw}")
                await cdp.eval("document.documentElement.style.zoom = '1'")

                # Cold /symonchat/ transfer & SymonChat mobile/rotation/3G slow-network check
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                await cdp.call("Network.clearBrowserCache")
                cdp.events.clear()
                t0 = time.perf_counter()
                await cdp.call("Page.navigate", {"url": self.url + "/symonchat/"})
                await cdp.wait_for("location.pathname === '/symonchat/' && !!document.querySelector('#sc-composer-input, textarea')", timeout=12.0)
                cold_chat_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                chat_chunks = [
                    e["params"]["response"]["url"].split("/")[-1]
                    for e in cdp.events
                    if e["method"] == "Network.responseReceived"
                    and "/assets/" in e["params"]["response"]["url"]
                ]
                chat_bytes = sum(
                    int(e["params"].get("encodedDataLength") or 0)
                    for e in cdp.events
                    if e["method"] == "Network.loadingFinished"
                )
                self.assertTrue(any("SymonChatPage" in c for c in chat_chunks), f"Expected SymonChatPage chunk: {chat_chunks}")

                # Landscape rotation on SymonChat + Slow 3G network reload back to /apps/
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 844, "height": 390, "deviceScaleFactor": 2, "mobile": True})
                await asyncio.sleep(0.15)
                self.assertLessEqual(
                    await cdp.eval("document.documentElement.scrollWidth"),
                    await cdp.eval("window.innerWidth") + 2,
                )
                await cdp.call("Network.emulateNetworkConditions", {
                    "offline": False,
                    "latency": 150,
                    "downloadThroughput": 400 * 1024 / 8,
                    "uploadThroughput": 200 * 1024 / 8,
                })
                await cdp.call("Page.navigate", {"url": self.url + "/apps/"})
                await cdp.wait_for(f"location.pathname === '/apps/' && {CARDS_JS}.length === 3", timeout=15.0)
                await cdp.call("Network.emulateNetworkConditions", {
                    "offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1,
                })

                # Revocation while open + bfcache/visibility refresh check
                await cdp.call("Page.navigate", {"url": self.url + "/calculate/"})
                await cdp.wait_for("location.pathname === '/calculate/'")
                self.auth.set_user_route_access(self.user_a["id"], self.r_calc["id"], False)
                # Direct API fails immediately with 403 while page is still open!
                st_rev, _, _ = self._http_call("POST", "/api/ravencalc/compute", self.tok_a, body=rc_body)
                self.assertEqual(st_rev, 403)
                # Going back to /apps/ refreshes catalog and removes ravencalc
                await cdp.eval("window.history.back()")
                await cdp.wait_for(f"location.pathname === '/apps/' && !{CARDS_JS}.includes('ravencalc')", timeout=8.0)

                # Expired session notice check: revoke Account A's active browser sessions server-side while on /apps/
                for sess in self.auth.list_sessions():
                    if sess.get("user_id") == self.user_a["id"]:
                        self.auth.revoke_session_by_id(int(sess["id"]))
                await cdp.eval("document.querySelector('[aria-label=\"Refresh apps\"]').click()")
                await cdp.wait_for("!!document.querySelector('#sc-signin-form') && !!document.querySelector('[data-session-expired=\"1\"]')")
                self.assertNotIn("usera@example.test", await cdp.eval("document.body.innerText"))

                # Account B sign-in on deep link /apps/ravencalc -> stays on portal with honest denial banner + Back button
                await self._browser_sign_in(cdp, "userb@example.test", "fixture-pass-b", self.url + "/apps/ravencalc", "/apps/ravencalc")
                await cdp.wait_for("!!document.querySelector('[role=alert]') && document.body.innerText.includes('Back to My apps')")
                self.assertEqual(await cdp.eval(CARDS_JS), ["symonchat"])
                await cdp.eval("Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('Back to My apps')).click()")
                await cdp.wait_for("location.pathname === '/apps/'")

                # Sign out as Account B -> verify zero account data remains
                await cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1366, "height": 850, "deviceScaleFactor": 1, "mobile": False})
                await cdp.wait_for("!!document.querySelector('button[aria-label=\"Sign Out\"]')")
                await cdp.eval("document.querySelector('button[aria-label=\"Sign Out\"]').click()")
                await cdp.wait_for("!document.body.innerText.includes('userb@example.test') && (!!document.querySelector('#sc-signin-form') || location.pathname === '/' || location.pathname === '/apps/')", timeout=8.0)
                self.assertNotIn("userb@example.test", await cdp.eval("document.body.innerText"))

                perf_report["bundle_isolation"] = {
                    "apps_chunks": apps_chunks,
                    "apps_loaded_chat_chunk": False,
                    "apps_cold_transfer_bytes": apps_bytes,
                    "symonchat_chunks": chat_chunks,
                    "symonchat_cold_transfer_bytes": chat_bytes,
                    "bytes_saved_on_apps_entry": max(0, chat_bytes - apps_bytes),
                }
                perf_report["client_timings_ms"] = {
                    "apps_cold_usable_ms": cold_apps_ms,
                    "apps_warm_n": len(warm_apps),
                    "apps_warm_p50_ms": _pct(warm_apps, 50),
                    "apps_warm_p95_ms": _pct(warm_apps, 95),
                    "symonchat_cold_usable_ms": cold_chat_ms,
                }
            finally:
                await close_cdp_page(self.devtools, ws, cdp, tid)

        asyncio.run(_run_browser())

        # 3. Separate In-Process HTTP Latency & Concurrency Benchmark (n=60 sequential + 10-way concurrent)
        fresh_a, _ = self.auth.authenticate_and_create_session("usera@example.test", "fixture-pass-a")
        self.auth.set_user_route_access(self.user_a["id"], self.r_calc["id"], True)

        def _bench(method: str, path: str, expect_code: int, n: int = 60) -> dict[str, object]:
            times, fails = [], 0
            for _ in range(n):
                t0 = time.perf_counter()
                st, _, _ = self._http_call(method, path, fresh_a)
                dt = (time.perf_counter() - t0) * 1000.0
                if st != expect_code:
                    fails += 1
                else:
                    times.append(dt)
            return {"n": n, "failures": fails, "p50_ms": _pct(times, 50), "p95_ms": _pct(times, 95), "mean_ms": round(statistics.mean(times), 2) if times else 0.0}

        cat_stats = _bench("GET", "/api/apps/catalog", 200, 60)
        auth_stats = _bench("GET", "/api/apps/notes/authorize", 204, 60)
        launch_stats = _bench("POST", "/api/apps/ravencalc/launch", 200, 60)

        # 10-way concurrent catalog + authorize mix (n=40 total)
        conc_times, conc_fails = [], 0
        def _one_conc(i: int) -> tuple[bool, float]:
            path = "/api/apps/catalog" if i % 2 == 0 else "/api/apps/notes/authorize"
            exp = 200 if i % 2 == 0 else 204
            t0 = time.perf_counter()
            st, _, _ = self._http_call("GET", path, fresh_a)
            return st == exp, (time.perf_counter() - t0) * 1000.0

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            for ok, ms in pool.map(_one_conc, range(40)):
                if ok:
                    conc_times.append(ms)
                else:
                    conc_fails += 1

        self.assertEqual(cat_stats["failures"], 0)
        self.assertEqual(auth_stats["failures"], 0)
        self.assertEqual(launch_stats["failures"], 0)
        self.assertEqual(conc_fails, 0)

        perf_report["api_http_latency_ms"] = {
            "catalog_seq": cat_stats,
            "authorize_seq": auth_stats,
            "launch_seq": launch_stats,
            "concurrent_10w_n40": {
                "n": 40,
                "workers": 10,
                "failures": conc_fails,
                "p50_ms": _pct(conc_times, 50),
                "p95_ms": _pct(conc_times, 95),
            },
        }
        out_path = os.getenv("SYMON_PORTAL_PERF_OUT")
        if out_path:
            Path(out_path).write_text(json.dumps(perf_report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
