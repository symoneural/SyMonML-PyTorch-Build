"""A real, disposable Caddy -> Flask -> FastAPI grant check and loopback app."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import uvicorn

from tests._browser_harness import free_port, terminate_procs, wait_for_endpoints
from tests.test_symon_portal_browser import ROOT, portal_api
from engine.app.browser_pool import read_pool
from engine.api.hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME
from scripts.render_browser_gateway import render

ROW = dict(id="notes", name="Notes", description="Private documents", upstream="http://127.0.0.1:12000")


class PoolTests(unittest.TestCase):
    def test_allowlist_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "apps.json"
            for rows in ([ROW, ROW], [dict(ROW, id="symonchat")], [dict(ROW, id="../")],
                         [dict(ROW, id="Bad")], [dict(ROW, extra="bad")], {"id": "test"}):
                path.write_text(json.dumps(rows))
                with self.assertRaises(ValueError):
                    read_pool(path)
            for bad in ("https://8.8.8.8:443", "http://10.1.1.1:8000", "http://127.0.0.1:8000/a",
                        "https://example.test:443", "https://127.0.0.1:70000", "http://127.0.0.1:80\n}"):
                path.write_text(json.dumps([dict(ROW, upstream=bad)]))
                with self.assertRaises(ValueError):
                    read_pool(path)
            path.write_text(json.dumps([dict(ROW, upstream="https://192.168.1.2:9443")]))
            self.assertIn("https://192.168.1.2:9443", render(path))


@unittest.skipUnless(shutil.which("caddy"), "Caddy required")
class GatewayTests(unittest.TestCase):
    def test_grant_proxy_and_revoke(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        hits = []

        class PrivateApp(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                hits.append((self.path, self.headers, data))
                if self.path.startswith("/run/notes/stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    last_id = self.headers.get("Last-Event-ID", "0")
                    self.wfile.write(f"id: 1\ndata: acct={self.headers.get('X-Symon-Account')};last={last_id}\n\n".encode())
                    self.wfile.flush()
                    return
                if self.path.startswith("/run/notes/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "https://evil.example.test/phish")
                    self.send_header("Set-Cookie", "evil=1")
                    self.end_headers()
                    return
                if self.path.startswith("/run/notes/assets/"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/javascript")
                    self.send_header("Service-Worker-Allowed", "/")
                    self.end_headers()
                    self.wfile.write(b"console.log('asset-ok');")
                    return
                self.send_response(200)
                self.send_header("Set-Cookie", "test=blocked")
                self.end_headers()
                self.wfile.write(b"App response")

            do_POST = do_GET

        app = ThreadingHTTPServer(("127.0.0.1", 0), PrivateApp)
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)
        threading.Thread(target=app.serve_forever, daemon=True).start()
        pool = root / "pool.json"
        pool.write_text(json.dumps([dict(ROW, upstream=f"http://127.0.0.1:{app.server_port}")]))
        self.enterContext(patch.dict(os.environ, SYMON_BROWSER_POOL=str(pool)))
        auth = AuthAccessHook(root / "auth.db")
        token, user = auth.register_customer("gateway@example.test", "fixture-only-password")
        grant = auth.create_route(slug="/apps/notes", name="Notes")
        port = free_port()
        api = portal_api(auth)
        server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port,
                                               log_level="error", loop="asyncio"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(setattr, server, "should_exit", True)
        upstream = f"http://127.0.0.1:{port}"
        wait_for_endpoints([upstream + "/api/auth/me"])
        auth_port = free_port()
        env = dict(os.environ, PORTAL_HOST="127.0.0.1", PORTAL_PORT=str(auth_port),
                   PORTAL_API_UPSTREAM=upstream, PORTAL_MCP_UPSTREAM=upstream, SYMON_REQUIRE_AUTH="1")
        flask = subprocess.Popen([sys.executable, str(ROOT / "portal" / "flask_app.py")], env=env)
        self.addCleanup(terminate_procs, flask)
        wait_for_endpoints([f"http://127.0.0.1:{auth_port}/api/auth/me"])
        gateway = free_port()
        conf = root / "Caddyfile"
        conf.write_text("{\n admin off\n auto_https off\n persist_config off\n}\n"
                        + f"http://:{gateway} {{\n bind 127.0.0.1\n"
                        + render(pool, auth_port) + 'respond /ping "ok"\n}\n')
        local = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root), XDG_DATA_HOME=str(root))
        proc = subprocess.Popen(["caddy", "run", "--config", str(conf)], env=local, cwd=root,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(terminate_procs, proc)
        wait_for_endpoints([f"http://127.0.0.1:{gateway}/ping"], timeout=5)
        headers = {"Cookie": f"{SESSION_COOKIE_NAME}={token}", "X-Symon-Account": "999999",
                   "Authorization": "Bearer fixture", "Host": "portal.example.test"}

        def send_full(h, path="/run/notes/records?q=42", body=None):
            conn = http.client.HTTPConnection("127.0.0.1", gateway, timeout=4)
            try:
                conn.request("GET" if body is None else "POST", path, body, h)
                response = conn.getresponse()
                payload = response.read()
                self.assertIsNone(response.getheader("Set-Cookie"))
                self.assertIsNone(response.getheader("Service-Worker-Allowed"))
                return response.status, dict(response.getheaders()), payload
            finally:
                conn.close()

        def send(h, path="/run/notes/records?q=42", body=None):
            return send_full(h, path, body)[0]

        self.assertEqual(send({}), 401)
        self.assertEqual(send(headers), 404)
        self.assertEqual(send(headers, "/run/unknown/"), 404)
        self.assertFalse(hits)
        auth.set_user_route_access(user["id"], grant["id"], True)
        # Prefix + repeated/encoded query strings + credential stripping
        st, resp_h, body_bytes = send_full(headers, "/run/notes/records?tag=a&tag=b&q=hello%20world")
        self.assertEqual(st, 200)
        self.assertEqual(body_bytes, b"App response")
        self.assertEqual(resp_h.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp_h.get("Referrer-Policy"), "no-referrer")
        self.assertIn("no-store", resp_h.get("Cache-Control", ""))
        url, forwarded, _ = hits[0]
        self.assertEqual(url, "/run/notes/records?tag=a&tag=b&q=hello%20world")
        self.assertEqual(forwarded.get_all("X-Symon-Account"), [str(user["id"])])
        self.assertNotIn("Cookie", forwarded)
        self.assertNotIn("Authorization", forwarded)

        # Static asset delivery & Service-Worker-Allowed stripped
        st_a, _, body_a = send_full(headers, "/run/notes/assets/app.js")
        self.assertEqual(st_a, 200)
        self.assertEqual(body_a, b"console.log('asset-ok');")

        # Upstream Location redirect header stripped (cannot redirect client off-origin)
        st_r, resp_r, _ = send_full(headers, "/run/notes/redirect")
        self.assertEqual(st_r, 302)
        self.assertNotIn("Location", resp_r)

        # SSE stream + reconnect with Last-Event-ID
        st_s1, _, body_s1 = send_full(headers, "/run/notes/stream")
        self.assertEqual(st_s1, 200)
        self.assertIn(f"acct={user['id']};last=0".encode(), body_s1)
        st_s2, _, body_s2 = send_full(dict(headers, **{"Last-Event-ID": "1"}), "/run/notes/stream")
        self.assertEqual(st_s2, 200)
        self.assertIn(f"acct={user['id']};last=1".encode(), body_s2)

        # POST origin verification
        self.assertEqual(send(dict(headers, Origin="https://portal.example.test"), body=b"data"), 200)
        self.assertEqual(hits[-1][-1], b"data")
        self.assertEqual(send(dict(headers, Origin="https://foreign.example.test"), body=b"x"), 403)
        self.assertEqual(send(headers, body=b"x"), 403)

        # Account switch: User B denied until granted, then receives User B's exact X-Symon-Account
        token_b, user_b = auth.register_customer("userb@example.test", "fixture-only-password")
        headers_b = {"Cookie": f"{SESSION_COOKIE_NAME}={token_b}", "Host": "portal.example.test"}
        self.assertEqual(send(headers_b), 404)
        auth.set_user_route_access(user_b["id"], grant["id"], True)
        st_b, _, _ = send_full(headers_b, "/run/notes/stream")
        self.assertEqual(st_b, 200)
        self.assertEqual(hits[-1][1].get_all("X-Symon-Account"), [str(user_b["id"])])

        # Revocation while open blocks reconnect immediately
        hits_before_revoke = len(hits)
        auth.set_user_route_access(user["id"], grant["id"], False)
        self.assertEqual(send(headers, "/run/notes/stream"), 404)
        self.assertEqual(len(hits), hits_before_revoke)

        # Stale pool mapping removal fails closed without restarting Caddy/FastAPI
        pool.write_text("[]", encoding="utf-8")
        self.assertEqual(send(headers_b, "/run/notes/records"), 404)
        self.assertEqual(len(hits), hits_before_revoke)

        # Restore pool, then simulate authorization upstream outage -> MUST fail closed (502/503, 0 upstream hits)
        pool.write_text(json.dumps([dict(ROW, upstream=f"http://127.0.0.1:{app.server_port}")]), encoding="utf-8")
        self.assertEqual(send(headers_b, "/run/notes/records"), 200)
        hits_before_outage = len(hits)
        terminate_procs(flask)
        st_out = send(headers_b, "/run/notes/records")
        self.assertIn(st_out, (502, 503))
        self.assertEqual(len(hits), hits_before_outage)
