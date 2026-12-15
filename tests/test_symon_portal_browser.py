"""Real Chromium-family sign-in, access changes and responsive portal checks.

Vite, Flask, the session and catalog routers use disposable files and loopback
ports. Hosted app names are fixtures, never connected to a real upstream.
No model, billing, external auth or production database is started.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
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
from engine.api.routes import app_gateway, app_portal, auth_and_access
from tests._browser_harness import (
    build_vite_bundle, close_cdp_page, find_chromium, free_port,
    launch_headless_chromium, open_cdp_page, terminate_procs, wait_for_endpoints,
)

SIZES = ((1366, 850), (390, 844), (360, 800), (768, 1024))
HOSTED = (
    ("notes", "Notes", "Write and organize your project notes."),
    ("files", "Files", "Browse documents in your workspace."),
    ("reports", "Reports", "Review activity and usage trends."),
)
CARDS = "Array.from(document.querySelectorAll('.sp-app-card'), el => el.dataset.appId)"
CALC = "document.querySelector('.sp-app-card[data-app-id=ravencalc]')"


def portal_api(auth: AuthAccessHook) -> FastAPI:
    rt = SimpleNamespace(auth_hook=auth, ADMIN_TOKEN="", REQUIRE_AUTH_ENV=True)
    rt._extract_session_user = partial(dependencies.extract_session_user, rt)
    rt._client_ip_from_request = dependencies.client_ip_from_request
    rt._check_login_rate_limit = partial(dependencies.check_login_rate_limit, rt)
    rt._record_login_result = partial(dependencies.record_login_result, rt)
    rt._customer_chat_status_payload = lambda: {"customer_chat_enabled": False}
    vars(rt).update(dependencies.make_auth_dependencies(rt))
    api = FastAPI()
    dependencies.register_security_middleware(api, rt, [])
    api.include_router(auth_and_access.build_router(rt))
    api.include_router(app_portal.build_router(rt))
    api.include_router(app_gateway.build_router(rt))
    # The admin boot Promise.all requires a billing summary. Only this unrelated
    # summary and chat availability are fixtures. All permission APIs are real.
    api.get("/api/admin/billing/summary")(lambda: {"wallets": []})
    api.get("/api/chat/status")(rt._customer_chat_status_payload)
    return api


class SymonPortalBrowser(unittest.TestCase):
    def setUp(self):
        browser = os.getenv("SYMON_TEST_BROWSER") or find_chromium()
        if not browser:
            self.skipTest("Chromium is required for browser tests")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        built, dist, msg = build_vite_bundle(ROOT, root / "dist")
        if not built:
            self.skipTest(msg)
        pool = root / "browser-pool.json"
        pool.write_text(json.dumps([
            {"id": key, "name": name, "description": text, "upstream": "http://127.0.0.1:1"}
            for key, name, text in (*HOSTED, ("studio", "Studio", "Create designs."))
        ]), encoding="utf-8")
        self.enterContext(patch.dict(os.environ, SYMON_BROWSER_POOL=str(pool)))
        self.auth = AuthAccessHook(root / "test.sqlite")
        self.customer_token, user = self.auth.register_customer("alex@example.test", "fixture-only-password")
        self.uid = user["id"]
        self.auth.create_route(slug="/ravencalc", name="RavenCalc")
        for key, name, _ in HOSTED:
            self.auth.create_route(slug=f"/apps/{key}", name=name)
        self.routes = {r["slug"]: r["id"] for r in self.auth.list_routes()}
        self.grant("/ravencalc", True)
        for key, _, _ in HOSTED:
            self.grant(f"/apps/{key}", True)

        api_port = free_port()
        server = uvicorn.Server(uvicorn.Config(portal_api(self.auth), host="127.0.0.1",
                                               port=api_port, log_level="error", loop="asyncio"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(setattr, server, "should_exit", True)
        upstream = f"http://127.0.0.1:{api_port}"
        wait_for_endpoints([upstream + "/api/auth/me"])
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        env = dict(os.environ, PORTAL_HOST="127.0.0.1", PORTAL_PORT=str(port),
                   PORTAL_WEB_DIST_DIR=str(dist), PORTAL_API_UPSTREAM=upstream,
                   PORTAL_MCP_UPSTREAM=upstream, SYMON_REQUIRE_AUTH="1")
        flask = subprocess.Popen([sys.executable, str(ROOT / "portal" / "flask_app.py")], env=env)
        self.addCleanup(terminate_procs, flask)
        wait_for_endpoints([self.url + "/api/auth/me", self.url + "/apps/"])
        self.devtools = free_port()
        with patch.dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / "config")):
            chrome = launch_headless_chromium(browser, self.devtools, root / "profile")
        self.addCleanup(terminate_procs, chrome)
        wait_for_endpoints([f"http://127.0.0.1:{self.devtools}/json/version"])

    def grant(self, slug: str, allowed: bool):
        self.auth.set_user_route_access(self.uid, self.routes[slug], allowed)

    async def sign_in(self, cdp):
        await cdp.wait_for("document.querySelector('[data-nav-id=apps]') !== null")
        await cdp.eval("document.querySelector('[data-nav-id=apps]').click()")
        await cdp.wait_for("document.querySelector('#sc-signin-form') !== null")
        self.assertEqual(await cdp.eval("new URLSearchParams(location.search).get('next')"), "/apps/")
        for selector, value in (("#sc-in-email", "alex@example.test"), ("#sc-in-pw", "fixture-only-password")):
            await cdp.eval(f"document.querySelector('{selector}').focus()")
            await cdp.call("Input.insertText", {"text": value})
        await cdp.eval("document.querySelector('#sc-signin-form').requestSubmit()")
        await cdp.wait_for(f"location.pathname === '/apps/' && {CARDS}.length === 5")

    async def check_size(self, cdp, width, height):
        await cdp.call("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": height, "deviceScaleFactor": 2 if width < 820 else 1,
            "mobile": width < 820,
        })
        await cdp.call("Emulation.setTouchEmulationEnabled", {"enabled": width < 820})
        await cdp.eval("document.fonts.ready.then(() => true)")
        await asyncio.sleep(0.2)
        self.assertCountEqual(await cdp.eval(CARDS), ["symonchat", "ravencalc", "notes", "files", "reports"])
        self.assertTrue(await cdp.eval("""Array.from(document.querySelectorAll('.sp-app-card')).every(el => {
            const r = el.getBoundingClientRect();
            return r.width >= 44 && r.height >= 44 && r.left >= 0 && r.right <= innerWidth + 1;
        })"""))
        self.assertLessEqual(await cdp.eval("document.documentElement.scrollWidth"), width + 1)
        if folder := os.getenv("SYMON_PORTAL_SCREENSHOTS"):
            dest = Path(folder) / f"portal-{width}.png"
            image = await cdp.call("Page.captureScreenshot", {"format": "png"})
            dest.write_bytes(base64.b64decode(image["data"]))

    async def exercise(self):
        ws, cdp, tid = await open_cdp_page(self.devtools, self.url + "/", *SIZES[0])
        try:
            await self.sign_in(cdp)
            for width, height in SIZES:
                with self.subTest(width=width):
                    await self.check_size(cdp, width, height)
            await cdp.eval("document.querySelector('input[type=search]').focus()")
            await cdp.call("Input.insertText", {"text": "raven"})
            await cdp.wait_for(f"{CARDS}.length === 1")
            self.assertEqual(await cdp.eval(CARDS), ["ravencalc"])
            # Launch with browser-dispatched touch input at a phone viewport.
            await cdp.call("Emulation.setDeviceMetricsOverride", {
                "width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True,
            })
            point = await cdp.eval(f"""(() => {{
                const r = {CALC}.getBoundingClientRect();
                return {{x: r.left + r.width / 2, y: r.top + r.height / 2}};
            }})()""")
            await cdp.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
            await cdp.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            await cdp.wait_for("location.pathname === '/calculate/' && !!document.querySelector('#rc-standalone-shell')")
            await cdp.call("Page.navigate", {"url": self.url + "/apps/"})
            await cdp.wait_for(f"{CARDS}.length === 5")
            # A stale card may remain visible after an admin changes access.
            self.grant("/ravencalc", False)
            await cdp.eval(f"{CALC}.click()")
            await cdp.wait_for("!!document.querySelector('[role=alert]')")
            self.assertEqual(await cdp.eval("location.pathname"), "/apps/")
            self.assertTrue(any(
                e["params"]["response"]["status"] == 404
                and e["params"]["response"]["url"].endswith("/api/apps/ravencalc/launch")
                for e in cdp.events if e["method"] == "Network.responseReceived"
            ))
            for slug in ["/symonchat", *(f"/apps/{key}" for key, _, _ in HOSTED)]:
                self.grant(slug, False)
            await cdp.call("Page.reload", {"ignoreCache": True})
            await cdp.wait_for("document.body?.innerText.includes('No apps assigned yet')")
            self.assertEqual(await cdp.eval(CARDS), [])
            self.auth.update_user(self.uid, actor=SYSTEM_ACTOR, active=False)
            await cdp.eval("document.querySelector('[aria-label=\"Refresh apps\"]').click()")
            await cdp.wait_for("!!document.querySelector('#sc-signin-form')")
            self.assertNotIn("alex@example.test", await cdp.eval("document.body.innerText"))
        finally:
            await close_cdp_page(self.devtools, ws, cdp, tid)

    def customer_ids(self):
        request = urllib.request.Request(self.url + "/api/apps/catalog", headers={
            "Cookie": f"{SESSION_COOKIE_NAME}={self.customer_token}",
        })
        with urllib.request.urlopen(request, timeout=5) as response:
            return [app["id"] for app in json.load(response)["apps"]]

    async def exercise_admin(self):
        self.auth.create_user("admin@example.test", role="admin", password="admin-fixture-only")
        ws, cdp, tid = await open_cdp_page(self.devtools, self.url + "/administration/routes/")
        try:
            await cdp.wait_for("!!document.querySelector('form input[name=email]')")
            for key, value in (("email", "admin@example.test"), ("password", "admin-fixture-only")):
                await cdp.eval(f"document.querySelector('form input[name={key}]').focus()")
                await cdp.call("Input.insertText", {"text": value})
            await cdp.eval("document.querySelector('input[name=email]').form.requestSubmit()")
            await cdp.wait_for("location.pathname === '/administration/routes/' && !!document.querySelector('[name=appId]')")
            for key, value in (("appId", "studio"), ("appName", "Studio")):
                await cdp.eval(f"document.querySelector('[name={key}]').focus()")
                await cdp.call("Input.insertText", {"text": value})
            await cdp.eval("document.querySelector('[name=appId]').form.querySelector('button[type=submit]').click()")
            await cdp.wait_for("document.body.innerText.includes('/apps/studio')")
            route = next(r for r in self.auth.list_routes() if r["slug"] == "/apps/studio")
            self.assertFalse(route["is_public"])
            self.assertFalse(route["target_url"])
            self.assertNotIn("studio", self.customer_ids())

            await cdp.eval("document.querySelector('[data-admin-tab=users]').click()")
            await cdp.wait_for("location.pathname === '/administration/users/' && document.body.innerText.includes('alex@example.test')")
            editor = f"#apps-for-{self.uid}"
            checkbox = f"document.querySelector('{editor} input[aria-label=Studio]')"
            for grant in (True, False):
                await cdp.eval("""Array.from(document.querySelectorAll('.admin-row-title'))
                    .find(e => e.textContent === 'alex@example.test')
                    .closest('.admin-row').querySelector('button[aria-expanded]').click()""")
                await cdp.wait_for(f"!!{checkbox}")
                self.assertEqual(await cdp.eval(f"{checkbox}.checked"), not grant)
                await cdp.eval(f"{checkbox}.click()")
                await cdp.eval(f"document.querySelector('{editor} button[type=submit]').click()")
                await cdp.wait_for(f"!document.querySelector('{editor}')")
                # The customer's existing session must see both changes immediately.
                self.assertEqual("studio" in self.customer_ids(), grant)
        finally:
            await close_cdp_page(self.devtools, ws, cdp, tid)

    def test_admin_register_grant_and_revoke(self):
        asyncio.run(self.exercise_admin())

    def test_portal_sign_in_launch_and_revocation(self):
        asyncio.run(self.exercise())


if __name__ == "__main__":
    unittest.main()
