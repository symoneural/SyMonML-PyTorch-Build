#!/usr/bin/env python3
"""Unit tests for SyMoNeuRaL Python SDK (stdio default + http switch)."""
from __future__ import annotations

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bridges.sdks.python.symon_sdk import SymonPythonClient  # noqa: E402


class _MockHttp(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        raw = json.dumps({"status": "ok", "transport_hit": "http"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class PythonSdkTests(unittest.TestCase):
    def test_stdio_profile_mcp_and_http_switch(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockHttp)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        client = SymonPythonClient(
            transport="stdio",
            api_base_url=f"http://127.0.0.1:{srv.server_address[1]}",
        )
        self.addCleanup(client.close)

        prof = client.context_profile()
        self.assertTrue(prof["ok"])
        self.assertEqual(prof["identity"]["brand"], "SyMoNeuRaL")
        tools = client.mcp_tools()
        self.assertGreaterEqual(len(tools), 12)

        client.set_transport("http")
        h = client.health()
        self.assertEqual(h["transport_hit"], "http")


if __name__ == "__main__":
    unittest.main(verbosity=2)
