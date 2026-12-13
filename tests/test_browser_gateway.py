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
from hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME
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

        def send(h, path="/run/notes/records?q=42", body=None):
            conn = http.client.HTTPConnection("127.0.0.1", gateway, timeout=4)
            try:
                conn.request("GET" if body is None else "POST", path, body, h)
                response = conn.getresponse()
                response.read()
                self.assertIsNone(response.getheader("Set-Cookie"))
                return response.status
            finally:
                conn.close()

        self.assertEqual(send({}), 401)
        self.assertEqual(send(headers), 404)
        self.assertEqual(send(headers, "/run/unknown/"), 404)
        self.assertFalse(hits)
        auth.set_user_route_access(user["id"], grant["id"], True)
        self.assertEqual(send(headers), 200)
        url, forwarded, _ = hits[0]
        self.assertEqual(url, "/run/notes/records?q=42")
        self.assertEqual(forwarded.get_all("X-Symon-Account"), [str(user["id"])])
        self.assertNotIn("Cookie", forwarded)
        self.assertNotIn("Authorization", forwarded)
        self.assertEqual(send(dict(headers, Origin="https://portal.example.test"), body=b"data"), 200)
        self.assertEqual(hits[-1][-1], b"data")
        self.assertEqual(send(dict(headers, Origin="https://foreign.example.test"), body=b"x"), 403)
        self.assertEqual(send(headers, body=b"x"), 403)
        auth.set_user_route_access(user["id"], grant["id"], False)
        self.assertEqual(send(headers), 404)
        self.assertEqual(len(hits), 2)
