#!/usr/bin/env python3
"""
engine/api/webhook_edge.py — Minimal Router-Boundary Stripe Webhook Relay (:9100)
================================================================================
Caddy routes public external Stripe webhooks arriving past the router
(``/api/billing/webhook``) to ``127.0.0.1:9100``. When local transport is set to
``stdio``, ALL other local HTTP endpoints on ``:9100`` remain disabled (returning
403), while external ``POST /api/billing/webhook`` is piped directly over
``stdin``/``stdout`` into ``engine/api/stdio_server.py``.
"""

from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.ipc import (  # noqa: E402
    StdioAsgiProxyClient,
    UdsAsgiProxyClient,
    get_local_transport,
    get_uds_socket_path,
)

_BRIDGE = StdioAsgiProxyClient(ROOT / "engine" / "api" / "stdio_server.py")
_UDS_BRIDGE = UdsAsgiProxyClient()


class WebhookEdgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json", *, close: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, b'{"status":"ok","role":"router-webhook-edge","local_transport":"stdio"}')
            return
        self._send(
            403,
            b'{"error":"local HTTP disabled","detail":"All machine-local connections use stdio; only external /api/billing/webhook crosses the router boundary."}',
        )

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] != "/api/billing/webhook":
            self._send(
                403,
                b'{"error":"local HTTP disabled","detail":"Only /api/billing/webhook accepted at router boundary."}',
                close=True,
            )
            return
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length > 0 else b""
        hdrs = [(k, v) for k, v in self.headers.items() if k.lower() != "content-length"]
        bridge = _UDS_BRIDGE if (get_local_transport() == "uds" and get_uds_socket_path().exists()) else _BRIDGE
        status, resp_hdrs, payload = bridge.request_bytes(
            method="POST",
            path="/api/billing/webhook",
            headers=hdrs,
            body=body,
            client_ip=self.client_address[0],
            timeout=30.0,
        )
        ctype = dict((k.lower(), v) for k, v in resp_hdrs).get("content-type", "application/json")
        self._send(status, payload, ctype)


def main() -> None:
    host = os.environ.get("API_HOST", "127.0.0.1")
    port = int(os.environ.get("API_PORT", "9100"))
    server = ThreadingHTTPServer((host, port), WebhookEdgeHandler)
    print(f"Serving router-boundary Stripe webhook relay on http://{host}:{port} -> stdio", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
