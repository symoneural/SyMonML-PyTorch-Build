#!/usr/bin/env python3
"""
bridges/mcp-outputs/symon-mcp/http_server.py — Native HTTP + SSE MCP Output Server (Port 9300).
Uses Python stdlib ThreadingHTTPServer (zero extra dependencies).

Endpoints:
  GET  /health     - Bridge liveness & upstream hook reachability
  GET  /mcp/tools  - List registered MCP tools (JSON)
  POST /mcp        - JSON-RPC 2.0 MCP endpoint (initialize, tools/list, tools/call)
  GET  /mcp/sse    - SSE stream advertising POST /mcp endpoint + keepalive pings
"""

from __future__ import annotations

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_MCP_DIR = str(Path(__file__).resolve().parent)
if _MCP_DIR not in sys.path:
    sys.path.insert(0, _MCP_DIR)

from hooks import api_hook, cpp_hook, minio_hook
from tools import SERVER_INFO, TOOL_DEFINITIONS, handle_jsonrpc


def _read_port() -> int:
    pf = Path(__file__).resolve().parent / "PORT"
    return int(pf.read_text(encoding="utf-8").strip()) if pf.is_file() else 9300


MCP_PORT = int(os.environ.get("MCP_PORT", str(_read_port())))
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")


class MCPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send_json(self, code: int, payload: dict, *, close: bool = False) -> None:
        raw = json.dumps(payload).encode("utf-8")
        if close:
            self.close_connection = True
        self.send_response(code)
        self._cors()
        if close:
            self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path in {"/health", "/mcp/health"}:
            # Cheap liveness only. The previous version ran `mc ls --recursive
            # --json` via subprocess on every probe, which turned a polling
            # health check into a continuous MinIO load generator. Callers
            # who want MinIO status should hit `tools/call list_minio_artifacts`
            # explicitly — that goes through the usual bridge auth gate.
            api_ok = False
            try:
                api_hook.health()
                api_ok = True
            except Exception:
                api_ok = False
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "bridges/mcp-outputs/symon-mcp",
                    "server": SERVER_INFO,
                    "port": MCP_PORT,
                    "transports": ["http", "sse", "stdio"],
                    "upstreams": {
                        "api_url": api_hook.api_base_url(),
                        "api_up": api_ok,
                        "cpp": cpp_hook.cpp_health(),
                    },
                },
            )
            return

        if self.path == "/mcp/tools":
            self._send_json(200, {"server": SERVER_INFO, "tools": TOOL_DEFINITIONS})
            return

        if self.path == "/mcp/sse":
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                bound_port = getattr(self.server, "server_port", MCP_PORT)
                self.wfile.write(f"event: endpoint\ndata: http://{MCP_HOST}:{bound_port}/mcp\n\n".encode("utf-8"))
                self.wfile.flush()
                while True:
                    time.sleep(15)
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return

        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path not in {"/mcp", "/"}:
            self._send_json(404, {"error": "use POST /mcp"}, close=True)
            return
        # Request-body size cap. MCP JSON-RPC calls are small by nature (tool
        # names + arguments); 1 MiB is far above any legitimate call. Without a
        # cap, an attacker could submit a multi-GB body and exhaust memory on
        # json.loads. Env var MCP_MAX_BODY_BYTES overrides (bytes).
        max_body = int(os.environ.get("MCP_MAX_BODY_BYTES", str(1024 * 1024)))
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Content-Length header"},
                },
                close=True,
            )
            return
        if length < 0 or length > max_body:
            self._send_json(
                413,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": f"Request body too large ({length} > {max_body} bytes)"},
                },
                close=True,
            )
            return
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            self._send_json(
                400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            )
            return

        resp = handle_jsonrpc(req)
        if resp is None:
            self.send_response(202)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send_json(200, resp)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[symon-mcp] {self.address_string()} - {fmt % args}\n")


def main() -> None:
    server = ThreadingHTTPServer((MCP_HOST, MCP_PORT), MCPHandler)
    sys.stderr.write(f"SyMoNeuRaL MCP bridge listening on http://{MCP_HOST}:{MCP_PORT}/mcp (SSE: /mcp/sse)\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
