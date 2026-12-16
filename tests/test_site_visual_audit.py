#!/usr/bin/env python3
"""Full-site visual audit: every public page, the signed-in chat, RavenCalc flows, phone and desktop.

What it checks on every page, at 390x844 (iPhone) and 1440x900 (desktop):
  - page_overflow_x      the page scrolls sideways (something is wider than the screen)
  - element_offscreen    an element runs past the right edge with no scrolling container to hold it
  - wider_than_column    content wider than the scrolling column it sits in (the column would scroll sideways)
  - content_clipped      content is cut off by an `overflow: hidden` parent (e.g. math, code, tables)
  - placeholder_clipped  an input/textarea placeholder is too long for its box
  - broken_image         an <img> failed to load
  - js_exception / console_error   uncaught errors or console.error output
  - http_error           a same-origin page/asset/API request returned 404 or 5xx
  - flow_failed          an interactive flow (RavenCalc compute/plot, chat cards) didn't produce its result
Notices (listed for review, not failures):
  - scrolls_sideways     on a phone, a box whose content is hidden until swiped (iOS shows no scrollbar)

Every page also gets a screenshot. The report (report.md + report.json + PNGs) goes to
$SYMON_AUDIT_OUT, or a temp dir printed at the end.

Modes:
  python -m unittest tests.test_site_visual_audit
      Disposable local stack: temp SQLite DBs, CPU dummy model (tests/_stub_api_runner.py),
      SYMON_AUTOLOAD=0, CUDA_VISIBLE_DEVICES="" -- never touches live data, wallets or the GPU.
  python tests/test_site_visual_audit.py --live https://symoneural.com
      Read-only pass over the live site's public pages (no sign-in, no form submissions).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests._browser_harness import (  # noqa: E402
    build_vite_bundle,
    cleanup_dirs,
    close_cdp_page,
    find_chromium,
    free_port,
    launch_headless_chromium,
    open_cdp_page,
    terminate_procs,
    wait_for_endpoints,
)

VIEWPORTS = {"phone": (390, 844, True), "desktop": (1440, 900, False)}
GUEST_PAGES = ["/", "/architecture/", "/gallery/", "/pricing/", "/calculate/", "/symonchat/", "/privacy/", "/administration/"]
ERROR_KINDS = {
    "page_overflow_x", "element_offscreen", "wider_than_column", "content_clipped", "placeholder_clipped", "broken_image",
    "js_exception", "console_error", "http_error", "flow_failed",
}

# Long math, code, tables and a RavenCalc card: the content that breaks narrow layouts.
STRESS_MARKDOWN = (
    "A great test is $\\int x^2\\sin(x)\\,dx$, which needs integration by parts twice:\n\n"
    "$$\\int x^2 \\sin(x)\\, dx = -x^2\\cos(x) + 2x\\sin(x) + 2\\cos(x) + C \\quad"
    "\\text{and}\\quad \\frac{d}{dx}\\left[x^3\\sin(x)\\right] = 3x^2\\sin(x) + x^3\\cos(x)$$\n\n"
    "Inline path: `C:/very/long/path/without/any/spaces/that/should/wrap/or/scroll/inside/the/bubble.ts`\n\n"
    "```python\nresult = sympy.integrate(x**2 * sympy.sin(x), x)  # a deliberately long line of code that is wider than a phone\n```\n\n"
    "| Operation | Input | Result | Notes |\n|---|---|---|---|\n"
    "| integrate | x**2*sin(x) | -x**2*cos(x) + 2*x*sin(x) + 2*cos(x) | by parts twice, verified symbolically |\n"
)

AUDIT_JS = r"""
(() => {
  const vw = window.innerWidth, out = [];
  const de = document.documentElement;
  if (de.scrollWidth > vw + 1) out.push({kind: "page_overflow_x", target: "document", detail: `scrollWidth ${de.scrollWidth}px > viewport ${vw}px`});
  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || Number(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const describe = (el) => {
    const cls = typeof el.className === "string" ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 2).join(".") : "";
    return el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") + (cls ? "." + cls : "");
  };
  const offCanvas = (el) => !!el.closest('[aria-hidden="true"], [inert], dialog:not([open]), .katex-mathml, .sr-only, .visually-hidden');
  const reported = [];
  for (const el of document.querySelectorAll("body *")) {
    if (!visible(el) || offCanvas(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right <= vw + 1 || r.left >= vw) continue;
    if (reported.some((p) => p.contains(el))) continue;
    let a = el.parentElement, verdict = "offscreen";
    while (a && a !== document.body) {
      const cs = getComputedStyle(a);
      if (cs.position === "fixed" && a.getBoundingClientRect().left >= vw) { verdict = "ok"; break; }
      if (cs.overflowX === "auto" || cs.overflowX === "scroll") {
        const sideways = a.scrollWidth > a.clientWidth + 1, vertical = a.scrollHeight > a.clientHeight + 1;
        const tallColumn = a.clientHeight > window.innerHeight * 0.5;  // a page-level column, not a small preview box
        verdict = a.getBoundingClientRect().right > vw + 1 ? "offscreen" : (sideways && vertical && tallColumn ? "column" : "ok");
        break;
      }
      if (cs.overflowX === "hidden" || cs.overflowX === "clip") {
        verdict = a.getBoundingClientRect().right <= vw + 1 ? "clipped" : "offscreen";
        break;
      }
      a = a.parentElement;
    }
    if (verdict === "ok") continue;
    reported.push(el);
    out.push({
      kind: verdict === "clipped" ? "content_clipped" : verdict === "column" ? "wider_than_column" : "element_offscreen",
      target: describe(el),
      detail: `right edge at ${Math.round(r.right)}px, viewport ${vw}px` + (a && a !== document.body ? `, inside ${describe(a)}` : ""),
    });
  }
  const ctx = document.createElement("canvas").getContext("2d");
  for (const f of document.querySelectorAll("input[placeholder], textarea[placeholder]")) {
    if (!visible(f) || f.value || !f.placeholder) continue;
    const cs = getComputedStyle(f);
    ctx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    const need = ctx.measureText(f.placeholder).width;
    const inner = f.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.3;
    const lines = f.tagName === "TEXTAREA"
      ? Math.max(1, Math.floor((f.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom)) / lh + 0.2))
      : 1;
    if (need > inner * lines * 0.98) out.push({
      kind: "placeholder_clipped", target: describe(f),
      detail: `"${f.placeholder.slice(0, 40)}" needs ~${Math.round(need)}px, box has ${Math.round(inner)}px x ${lines} line(s)`,
    });
  }
  for (const el of document.querySelectorAll("body *")) {
    if (vw > 500 || !visible(el) || offCanvas(el)) continue;
    const cs = getComputedStyle(el);
    if ((cs.overflowX === "auto" || cs.overflowX === "scroll") && el.scrollWidth > el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1) {
      out.push({kind: "scrolls_sideways", target: describe(el), detail: `${el.scrollWidth - el.clientWidth}px hidden until swiped` + (el.classList.contains("is-overflowing") ? " (edge cue shown)" : "")});
    }
  }
  for (const img of document.images) {
    if (visible(img) && img.complete && img.naturalWidth === 0) out.push({kind: "broken_image", target: img.currentSrc || img.src, detail: "image failed to load"});
  }
  return out;
})()
"""

SET_INPUT_JS = r"""
((selector, value) => {
  const el = document.querySelector(selector);
  if (!el) return false;
  const proto = el.tagName === "SELECT" ? HTMLSelectElement.prototype
    : el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
  el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", {bubbles: true}));
  return true;
})
"""


class SiteAudit:
    """Drives Chromium over CDP, collects findings and screenshots for one base URL."""

    def __init__(self, cdp_port: int, base: str, out_dir: Path) -> None:
        self.cdp_port = cdp_port
        self.base = base.rstrip("/")
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.findings: list[dict[str, Any]] = []
        self.pages: list[dict[str, Any]] = []
        self.origin = urllib.parse.urlparse(self.base).netloc

    async def open(self, viewport: str):
        w, h, mobile = VIEWPORTS[viewport]
        ws, cdp, tid = await open_cdp_page(self.cdp_port, "about:blank", width=w, height=h, mobile=mobile, call_timeout=30.0)
        await cdp.call("Page.enable")
        return ws, cdp, tid

    async def goto(self, cdp, path: str, settle: float = 1.5) -> None:
        cdp.events.clear()
        await cdp.call("Page.navigate", {"url": self.base + path})
        await asyncio.sleep(0.3)
        await cdp.wait_for("document.readyState === 'complete'", timeout=20.0)
        await asyncio.sleep(settle)

    def _event_findings(self, cdp, label: str) -> None:
        for ev in cdp.events:
            method, p = ev.get("method"), ev.get("params", {})
            if method == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                text = (d.get("exception") or {}).get("description") or d.get("text") or "exception"
                self._add(label, "js_exception", "page", str(text).splitlines()[0][:240])
            elif method == "Runtime.consoleAPICalled" and p.get("type") == "error":
                text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
                self._add(label, "console_error", "console", text[:240])
            elif method == "Network.responseReceived":
                resp = p.get("response", {})
                status, url = int(resp.get("status") or 0), str(resp.get("url") or "")
                same = urllib.parse.urlparse(url).netloc == self.origin
                expected_auth = "/api/" in url and status in (401, 403)
                # "This chat isn't shared" is answered by a 404 from the public share API: the expected reply.
                expected_auth = expected_auth or ("/api/public/chat-shares/" in url and status == 404)
                if same and (status == 404 or status >= 500) and not expected_auth:
                    self._add(label, "http_error", url.replace(self.base, ""), f"HTTP {status}")

    def _add(self, label: str, kind: str, target: str, detail: str) -> None:
        key = (label, kind, target, detail)
        if any((f["page"], f["kind"], f["target"], f["detail"]) == key for f in self.findings):
            return
        self.findings.append({"page": label, "kind": kind, "target": target, "detail": detail})

    async def check(self, cdp, label: str) -> None:
        for item in await cdp.eval(AUDIT_JS) or []:
            self._add(label, item["kind"], item.get("target", ""), item.get("detail", ""))
        self._event_findings(cdp, label)
        shot = await cdp.call("Page.captureScreenshot", {"format": "png"})
        name = "".join(c if c.isalnum() else "_" for c in label).strip("_") + ".png"
        (self.out / name).write_bytes(base64.b64decode(shot["data"]))
        self.pages.append({"page": label, "screenshot": name})

    async def set_value(self, cdp, selector: str, value: str) -> bool:
        return bool(await cdp.eval(f"{SET_INPUT_JS}({json.dumps(selector)}, {json.dumps(value)})"))

    def write_report(self) -> Path:
        errors = [f for f in self.findings if f["kind"] in ERROR_KINDS]
        (self.out / "report.json").write_text(json.dumps({"base": self.base, "pages": self.pages, "findings": self.findings}, indent=1))
        lines = [f"# Site visual audit: {self.base}", "", f"{len(self.pages)} page views, {len(errors)} problems.", ""]
        if errors:
            lines += ["| Page | Problem | Element | Detail |", "| :--- | :--- | :--- | :--- |"]
            lines += [f"| {f['page']} | {f['kind']} | `{f['target']}` | {f['detail']} |" for f in errors]
        notices = [f for f in self.findings if f["kind"] not in ERROR_KINDS]
        if notices:
            lines += ["", "## Notices (review, not failures)", "", "| Page | Notice | Element | Detail |", "| :--- | :--- | :--- | :--- |"]
            lines += [f"| {f['page']} | {f['kind']} | `{f['target']}` | {f['detail']} |" for f in notices]
        lines += ["", "## Screenshots", ""] + [f"- {p['page']}: `{p['screenshot']}`" for p in self.pages]
        path = self.out / "report.md"
        path.write_text("\n".join(lines) + "\n")
        return path


async def audit_public_pages(audit: SiteAudit) -> None:
    for vp in VIEWPORTS:
        ws, cdp, tid = await audit.open(vp)
        try:
            for path in GUEST_PAGES:
                await audit.goto(cdp, path)
                await audit.check(cdp, f"guest {path} [{vp}]")
        finally:
            await close_cdp_page(audit.cdp_port, ws, cdp, tid)


async def audit_signed_in(audit: SiteAudit, email: str, password: str) -> None:
    for vp in VIEWPORTS:
        ws, cdp, tid = await audit.open(vp)
        try:
            await audit.goto(cdp, "/symonchat/", settle=0.5)
            ok = await cdp.eval(
                "fetch('/api/auth/login', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},"
                f" body: JSON.stringify({{email: {json.dumps(email)}, password: {json.dumps(password)}}})}}).then(r => r.ok)"
            )
            if not ok:
                audit._add(f"sign-in [{vp}]", "flow_failed", "/api/auth/login", "could not sign in the audit account")
                continue

            await audit.goto(cdp, "/symonchat/")
            await audit.check(cdp, f"chat empty [{vp}]")

            if vp == "phone":
                # The phone menu: the GPU card must not squeeze the navigation out of view. Checked at the height
                # Safari leaves with its toolbars showing (~664 px on a 6.1" iPhone), where the squeeze showed up.
                # The squeeze happens with the model loaded (full meters), so the card is fed a loaded reading.
                loaded = await cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": """
                  (() => {
                    const real = window.fetch.bind(window);
                    window.fetch = (url, opts) => String(url).includes('/api/public/gpu-status')
                      ? Promise.resolve(new Response(JSON.stringify({ok: true, name: 'RTX 5070 Ti', vram_used_mib: 14950,
                          vram_total_mib: 16303, util_pct: 97, temp_c: 61, power_w: 280, power_limit_w: 330}),
                          {headers: {'Content-Type': 'application/json'}}))
                      : real(url, opts);
                  })();"""})
                await cdp.call("Emulation.setDeviceMetricsOverride",
                               {"width": 390, "height": 664, "deviceScaleFactor": 2, "mobile": True})
                await audit.goto(cdp, "/symonchat/", settle=1.5)
                await cdp.eval("document.getElementById('btn-mobile-rail')?.click()")
                await asyncio.sleep(0.6)
                room = await cdp.eval("""(() => {
                  const drawer = document.querySelector('.side-drawer');
                  const body = drawer?.querySelector('.drawer-body');
                  const calc = drawer?.querySelector('[data-nav-id="ravencalc"]');
                  if (!drawer || !body || !calc) return null;
                  const b = body.getBoundingClientRect(), c = calc.getBoundingClientRect();
                  return { bodyShare: b.height / drawer.getBoundingClientRect().height,
                           calcVisible: c.top >= b.top && c.bottom <= b.bottom };
                })()""")
                if not room:
                    audit._add("phone menu [phone]", "flow_failed", ".side-drawer", "menu or its RavenCalc link did not render")
                elif room["bodyShare"] < 0.6 or not room["calcVisible"]:
                    audit._add("phone menu [phone]", "content_clipped", ".drawer-body",
                               f"navigation gets {room['bodyShare']:.0%} of the menu; RavenCalc visible without scrolling: {room['calcVisible']}")
                await audit.check(cdp, "phone menu open [phone]")
                await cdp.eval("document.querySelector('.drawer-close-btn')?.click()")
                await cdp.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": loaded["identifier"]})
                w, h, mobile = VIEWPORTS["phone"]
                await cdp.call("Emulation.setDeviceMetricsOverride",
                               {"width": w, "height": h, "deviceScaleFactor": 2, "mobile": mobile})
                await asyncio.sleep(0.3)

            # Seed a conversation with the content that breaks narrow screens, then audit it.
            conv = [{"id": "c_audit", "title": "audit", "messages": [
                {"role": "user", "content": "What's a good integral to test the calculator?"},
                {"role": "assistant", "content": STRESS_MARKDOWN, "meta": "Symon 27B", "appCards": [{
                    "app_id": "ravencalc", "kind": "interactive", "title": "RavenCalc", "standalone_href": "/calculate/",
                    "request": {"operation": "integrate", "expression": "x**2*sin(x)", "variable": "x"},
                }]},
            ]}]
            await cdp.eval(f"localStorage.setItem('symonchat_convs_v2_' + {json.dumps(email)}, {json.dumps(json.dumps(conv))})")
            await audit.goto(cdp, "/symonchat/", settle=2.5)
            if not await cdp.eval("!!document.querySelector('.md-math-block')"):
                audit._add(f"chat math [{vp}]", "flow_failed", ".md-math-block", "seeded display math did not render")
            await audit.check(cdp, f"chat math+code+table+calc card [{vp}]")

            # Share the seeded chat, then open the link: the read-only copy must render the same content.
            await cdp.eval("document.getElementById('btn-share-chat')?.click()")
            try:
                await cdp.wait_for("!!document.getElementById('btn-share-create')", timeout=6.0)
                await audit.check(cdp, f"share dialog [{vp}]")
                await cdp.eval("document.getElementById('btn-share-create').click()")
                await cdp.wait_for("!!document.getElementById('sc-share-link')?.value", timeout=8.0)
                await audit.check(cdp, f"share dialog link [{vp}]")
                link = await cdp.eval("new URL(document.getElementById('sc-share-link').value).pathname")
                await audit.goto(cdp, link, settle=2.5)
                rendered = await cdp.eval(
                    "({turns: document.querySelectorAll('#shared-chat-log .turn').length,"
                    " math: !!document.querySelector('#shared-chat-log .md-math-block'),"
                    " card: !!document.querySelector('#shared-chat-log .rc-card')})")
                if rendered != {"turns": 2, "math": True, "card": True}:
                    audit._add(f"shared chat [{vp}]", "flow_failed", "#shared-chat-log", f"rendered {rendered}")
                await audit.check(cdp, f"shared chat [{vp}]")
                await audit.goto(cdp, "/share/AAAAAAAAAAAAAAAAAAAAAA/", settle=1.5)
                if not await cdp.eval("!!document.getElementById('shared-chat-missing')"):
                    audit._add(f"shared chat missing [{vp}]", "flow_failed", "#shared-chat-missing", "unknown link did not say so")
                await audit.check(cdp, f"shared chat missing [{vp}]")
            except AssertionError as exc:
                audit._add(f"share flow [{vp}]", "flow_failed", "#btn-share-chat", str(exc)[:200])

            # RavenCalc standalone: compute an integral and plot a function through the real UI.
            await audit.goto(cdp, "/calculate/", settle=2.0)
            await audit.check(cdp, f"ravencalc empty [{vp}]")
            await audit.set_value(cdp, 'select[aria-label="RavenCalc Operation"]', "integrate")
            await asyncio.sleep(0.2)
            await audit.set_value(cdp, 'input[aria-label="Mathematical expression"]', "x**2*sin(x)")
            await cdp.eval("document.querySelector('.rc-form button[type=submit]').click()")
            try:
                await cdp.wait_for("!!document.querySelector('.rc-result-box .katex')", timeout=15.0)
                await asyncio.sleep(0.5)
            except AssertionError:
                audit._add(f"ravencalc integrate [{vp}]", "flow_failed", ".rc-result-box", "Compute produced no rendered result")
            await audit.check(cdp, f"ravencalc integrate result [{vp}]")

            await audit.set_value(cdp, 'select[aria-label="RavenCalc Operation"]', "plot")
            await asyncio.sleep(0.2)
            await audit.set_value(cdp, 'input[aria-label="Mathematical expression"]', "x**3*sin(x)")
            await cdp.eval("document.querySelector('.rc-form button[type=submit]').click()")
            try:
                await cdp.wait_for("document.querySelectorAll('svg polyline').length > 0", timeout=15.0)
                await asyncio.sleep(0.5)
            except AssertionError:
                audit._add(f"ravencalc plot [{vp}]", "flow_failed", "svg polyline", "Plot produced no curve")
            await audit.check(cdp, f"ravencalc plot result [{vp}]")

            await audit.goto(cdp, "/symonchat/?custom_mcp=connected&server=Audit", settle=2.0)
            if not await cdp.eval("!!document.querySelector('.tools-page')"):
                audit._add(f"tools page [{vp}]", "flow_failed", ".tools-page", "Tools page did not open")
            await audit.check(cdp, f"tools page [{vp}]")

            await audit.goto(cdp, "/administration/users/", settle=2.0)
            await audit.check(cdp, f"admin users [{vp}]")
        finally:
            await close_cdp_page(audit.cdp_port, ws, cdp, tid)


class SiteVisualAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.chromium_bin = find_chromium()
        if not cls.chromium_bin:
            raise unittest.SkipTest("Chromium/Chrome not found.")
        try:
            import websockets  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"websockets required: {exc}") from exc
        from engine.api.hooks.auth_hook import AuthAccessHook

        cls.tmp = Path(tempfile.mkdtemp(prefix="symon-site-audit-"))
        cls.user_data = Path(tempfile.mkdtemp(prefix="symon-site-audit-chrome-"))
        cls.out = Path(os.environ.get("SYMON_AUDIT_OUT") or (cls.tmp / "report"))
        _, cls.dist, _ = build_vite_bundle(REPO_ROOT, cls.tmp / "dist", timeout=120)
        auth = AuthAccessHook(cls.tmp / "auth.sqlite3")
        auth.create_user("audit-owner@example.test", role="owner", password="AuditOwnerPass!123")

        cls.api_port, cls.portal_port, cls.cdp_port = free_port(), free_port(), free_port()
        api_env = {**os.environ, "API_PORT": str(cls.api_port), "SYMON_AUTOLOAD": "0", "SYMON_REQUIRE_AUTH": "1",
                   "SYMON_AUTH_DB": str(cls.tmp / "auth.sqlite3"), "SYMON_BILLING_DB": str(cls.tmp / "billing.sqlite3"),
                   "SYMON_CUSTOM_MCP_DB": str(cls.tmp / "custom_mcp.sqlite3"),
                   "SYMON_CHAT_SHARE_DB": str(cls.tmp / "chat_shares.sqlite3"),
                   "SYMON_OPEN_MCP_REGISTRY": str(cls.tmp / "open_mcp_registry.json"),
                   "SYMON_OPEN_MCP_CACHE_DB": str(cls.tmp / "open_mcp_cache.sqlite3"),
                   "SYMON_STRIPE_ENV": str(cls.tmp / "no_stripe.env"), "CUDA_VISIBLE_DEVICES": ""}
        cls.api_proc = subprocess.Popen([sys.executable, str(REPO_ROOT / "tests" / "_stub_api_runner.py")],
                                        cwd=str(REPO_ROOT), env=api_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        portal_env = {**os.environ, "PORTAL_HOST": "127.0.0.1", "PORTAL_PORT": str(cls.portal_port),
                      "PORTAL_API_UPSTREAM": f"http://127.0.0.1:{cls.api_port}", "PORTAL_MCP_UPSTREAM": "http://127.0.0.1:1",
                      "PORTAL_WEB_DIST_DIR": str(cls.dist), "SYMON_REQUIRE_AUTH": "1"}
        cls.portal_proc = subprocess.Popen([sys.executable, str(REPO_ROOT / "portal" / "flask_app.py")],
                                           env=portal_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.chrome_proc = launch_headless_chromium(cls.chromium_bin, cls.cdp_port, cls.user_data)
        wait_for_endpoints(
            [f"http://127.0.0.1:{cls.api_port}/health", f"http://127.0.0.1:{cls.portal_port}/",
             f"http://127.0.0.1:{cls.cdp_port}/json/version"],
            timeout=30.0, on_timeout=cls.tearDownClass, error_message="Audit stack failed to start.",
        )

    @classmethod
    def tearDownClass(cls) -> None:
        terminate_procs(getattr(cls, "chrome_proc", None), getattr(cls, "portal_proc", None), getattr(cls, "api_proc", None))
        cleanup_dirs(getattr(cls, "user_data", None))  # the temp dir holding the report is kept for review

    def test_shared_link_is_inert_and_opens_in_a_private_window(self) -> None:
        """A shared chat full of HTML/script payloads opens in a private window and nothing in it runs."""
        from tests._browser_harness import open_private_cdp_page

        payloads = [
            {"role": "user", "content": "<script>window.__xss='user-script'</script><img src=x onerror=\"window.__xss='img'\">"},
            {"role": "assistant", "content": (
                "Try [click me](javascript:window.__xss='link') and <b onmouseover=\"window.__xss='b'\">bold</b>.\n\n"
                "<svg onload=\"window.__xss='svg'\"><circle r='5'/></svg>\n\n"
                "```html\n<script>window.__xss='html-block'</script>\n```\n\n"
                "$$\\href{javascript:window.__xss='katex'}{x}$$"
            ), "appCards": [{"app_id": "ravencalc", "kind": "compute", "title": "<img src=x onerror=\"window.__xss='card'\">",
                              "result": {"text": "x", "latex": "\\href{javascript:alert(1)}{x}"}}]},
        ]
        base = f"http://127.0.0.1:{self.portal_port}"

        async def run() -> None:
            ws, cdp, tid = await open_cdp_page(self.cdp_port, f"{base}/symonchat/", width=1280, height=860)
            try:
                made = await cdp.eval(
                    "fetch('/api/auth/login', {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'},"
                    " body: JSON.stringify({email:'audit-owner@example.test', password:'AuditOwnerPass!123'})})"
                    f".then(() => fetch('/api/chat/shares', {{method:'POST', credentials:'same-origin',"
                    f" headers:{{'Content-Type':'application/json'}}, body: JSON.stringify({{title: 'XSS probe', messages: {json.dumps(payloads)}}})}}))"
                    ".then(r => r.json())")
            finally:
                await close_cdp_page(self.cdp_port, ws, cdp, tid)
            self.assertRegex(made.get("id", ""), r"^[A-Za-z0-9_-]{22}$", made)

            pcdp, close = await open_private_cdp_page(self.cdp_port, f"{base}{made['url']}")
            try:
                await pcdp.wait_for("!!document.getElementById('shared-chat-log')", timeout=10.0)
                await asyncio.sleep(0.8)
                # Hover everything in the shared log: no handler may fire. (Links are checked by href, not clicked:
                # clicking the RavenCalc card's own link navigates away and would leave nothing to check.)
                await pcdp.eval("""(() => { for (const el of document.querySelectorAll('#shared-chat-log *')) {
                    el.dispatchEvent(new MouseEvent('mouseover', {bubbles: true})); } })()""")
                await asyncio.sleep(0.4)
                state = await pcdp.eval("""(async () => ({
                  logShown: document.querySelectorAll('#shared-chat-log .turn').length,
                  xss: window.__xss || null,
                  signedIn: !!(await (await fetch('/api/auth/status')).json()).user,
                  cookies: document.cookie,
                  scripts: document.querySelectorAll('#shared-chat-log script').length,
                  iframes: document.querySelectorAll('#shared-chat-log iframe').length,
                  handlers: document.querySelectorAll('#shared-chat-log [onerror],#shared-chat-log [onload],#shared-chat-log [onmouseover]').length,
                  jsLinks: [...document.querySelectorAll('#shared-chat-log a')].filter(a => /^\\s*javascript:/i.test(a.getAttribute('href') || '')).length,
                  livePreview: document.querySelectorAll('#shared-chat-log [aria-label="Live Preview"]').length,
                  literal: document.querySelector('#shared-chat-log .turn.user .bubble')?.textContent?.includes('<script>'),
                }))()""")
            finally:
                await close()
            self.assertEqual(state, {"logShown": 2, "xss": None, "signedIn": False, "cookies": "", "scripts": 0, "iframes": 0,
                                     "handlers": 0, "jsLinks": 0, "livePreview": 0, "literal": True})

        asyncio.run(run())

    def test_full_site_visual_audit(self) -> None:
        audit = SiteAudit(self.cdp_port, f"http://127.0.0.1:{self.portal_port}", self.out)

        async def run() -> None:
            await audit_public_pages(audit)
            await audit_signed_in(audit, "audit-owner@example.test", "AuditOwnerPass!123")

        asyncio.run(run())
        report = audit.write_report()
        errors = [f for f in audit.findings if f["kind"] in ERROR_KINDS]
        print(f"\n[site audit] {len(audit.pages)} page views, {len(errors)} problems -> {report}")
        self.assertEqual(errors, [], f"Visual audit found {len(errors)} problems; see {report}")


def run_live(base: str) -> int:
    """Read-only audit of a live site's public pages (no sign-in, no form submissions)."""
    chromium = find_chromium()
    if not chromium:
        print("Chromium/Chrome not found.")
        return 2
    out = Path(os.environ.get("SYMON_AUDIT_OUT") or tempfile.mkdtemp(prefix="symon-live-audit-"))
    user_data = Path(tempfile.mkdtemp(prefix="symon-live-audit-chrome-"))
    port = free_port()
    proc = launch_headless_chromium(chromium, port, user_data)
    try:
        wait_for_endpoints([f"http://127.0.0.1:{port}/json/version"], timeout=20.0, error_message="Chromium failed to start.")
        audit = SiteAudit(port, base, out)
        asyncio.run(audit_public_pages(audit))
        report = audit.write_report()
    finally:
        terminate_procs(proc)
        cleanup_dirs(user_data)
    errors = [f for f in audit.findings if f["kind"] in ERROR_KINDS]
    print(f"{len(audit.pages)} page views, {len(errors)} problems -> {report}")
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--live":
        raise SystemExit(run_live(sys.argv[2]))
    unittest.main()
