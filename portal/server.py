#!/usr/bin/env python3
"""
portal/server.py — Zero-Dependency Multi-Route Portal, Landing & Auth-Gate Proxy
================================================================================
Serves the entire SyMoNeuRaL web surface from one clean stdlib Python server (:8000):
  - /                    -> Public "Under Construction" Landing Page (portal/landing.html)
  - /administration/     -> Login & Access Control Dashboard (portal/administration.html)
  - /symontraining/      -> SymonTraining Web Control (protected by session gate)
  - /portal/             -> SyMoNeuRaL Full Portal (protected by session gate)

Same-origin reverse proxy (with unbuffered SSE streaming & full HTTP verb/cookie support):
  - (/<mount>)?/api/*, /v1/*, /health, /docs, /openapi.json -> engine/api (:9100)
  - (/<mount>)?/mcp, /mcp/health, /mcp/*                    -> bridges/mcp-outputs/symon-mcp (:9300)

Pure Python stdlib (zero Node/npm, zero cross-zone Python imports).
"""

from __future__ import annotations

import http.client
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit

PORTAL_DIR = Path(__file__).resolve().parent
API_UPSTREAM = os.environ.get("PORTAL_API_UPSTREAM", "http://127.0.0.1:9100").rstrip("/")
MCP_UPSTREAM = os.environ.get("PORTAL_MCP_UPSTREAM", "http://127.0.0.1:9300").rstrip("/")
REQUIRE_AUTH_ENV = os.environ.get("SYMON_REQUIRE_AUTH", "0") == "1"

MOUNT_PREFIXES = ("/administration", "/symontraining", "/symonchat", "/portal")
PROTECTED_MOUNTS = ("/symontraining", "/portal")
API_PREFIXES = ("/api/", "/v1/", "/health", "/docs", "/openapi.json", "/redoc")
HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
}


def _read_port() -> int:
    pf = PORTAL_DIR / "PORT"
    if pf.is_file():
        return int(pf.read_text(encoding="utf-8").strip())
    return 8000


def _split_mount(path: str) -> tuple[str, str]:
    for prefix in MOUNT_PREFIXES:
        if path == prefix:
            return prefix, "/"
        if path.startswith(prefix + "/"):
            return prefix, path[len(prefix) :]
    return "", path


class PortalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        print(f"[portal] {self.address_string()} - {fmt % args}", flush=True)

    def _is_remote_host(self) -> bool:
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(":")[0].strip().lower()
        return bool(host) and host not in ("127.0.0.1", "localhost", "::1")

    def _check_upstream_auth(self, route_slug: str) -> int:
        """Ask engine/api /api/auth/check whether the browser's session cookie may access route_slug."""
        parsed = urlsplit(API_UPSTREAM)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        hdrs = {}
        if self.headers.get("Cookie"):
            hdrs["Cookie"] = self.headers["Cookie"]
        if self.headers.get("Authorization"):
            hdrs["Authorization"] = self.headers["Authorization"]
        conn = conn_cls(host, port, timeout=5)
        try:
            conn.request("GET", f"/api/auth/check?route={quote(route_slug, safe='/')}", headers=hdrs)
            resp = conn.getresponse()
            resp.read()
            return resp.status
        except Exception:
            return 401
        finally:
            conn.close()

    def _proxy(self, upstream_base: str, target_path_and_query: str) -> None:
        parsed = urlsplit(upstream_base)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection

        content_len = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(content_len) if content_len > 0 else None

        fwd_headers = {}
        for k, v in self.headers.items():
            if k.lower() in HOP_BY_HOP:
                continue
            fwd_headers[k] = v
        fwd_headers["X-Forwarded-For"] = self.headers.get("X-Forwarded-For") or self.client_address[0]
        if self.headers.get("Host") and "X-Forwarded-Host" not in fwd_headers:
            fwd_headers["X-Forwarded-Host"] = self.headers["Host"]

        conn = conn_cls(host, port, timeout=180)
        try:
            conn.request(self.command, target_path_and_query, body=body, headers=fwd_headers)
            resp = conn.getresponse()
            ctype = resp.getheader("Content-Type", "")
            is_sse = "text/event-stream" in ctype.lower()

            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in HOP_BY_HOP or (is_sse and kl == "content-length"):
                    continue
                self.send_header(k, v)

            if is_sse:
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while True:
                    chunk = resp.read1(1024) if hasattr(resp, "read1") else resp.read(256)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            else:
                payload = resp.read()
                if resp.getheader("Content-Length") is None:
                    self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if payload and self.command != "HEAD":
                    self.wfile.write(payload)
        except Exception as exc:
            msg = f'{{"error":"Upstream unreachable","detail":"{exc}"}}'.encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(msg)
        finally:
            conn.close()

    def _serve_file(self, target: Path) -> None:
        resolved = target.resolve()
        try:
            resolved.relative_to(PORTAL_DIR.resolve())
        except ValueError:
            self.send_error(403, "Forbidden")
            return
        if not resolved.is_file():
            self.send_error(404, "Not found")
            return

        data = resolved.read_bytes()
        ctype, _ = mimetypes.guess_type(str(resolved))
        if resolved.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif resolved.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif resolved.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        if resolved.suffix == ".html":
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' https://*.stripe.com; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self' https://*.stripe.com https://*.link.com; "
                "frame-src 'self' https://*.stripe.com https://*.link.com; img-src 'self' data: https://*.stripe.com;",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _dispatch(self) -> None:
        split = urlsplit(self.path)
        raw_path = split.path
        query = f"?{split.query}" if split.query else ""

        # Redirect bare mount points (/administration, /symontraining, /portal) -> trailing slash
        if raw_path in MOUNT_PREFIXES and self.command in ("GET", "HEAD"):
            self.send_response(301)
            self.send_header("Location", f"{raw_path}/{query}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        mount, stripped = _split_mount(raw_path)

        # Reverse proxy MCP & API requests from root OR any mount prefix
        if stripped == "/mcp/health":
            self._proxy(MCP_UPSTREAM, "/health" + query)
            return
        if stripped == "/mcp" or stripped.startswith("/mcp/"):
            self._proxy(MCP_UPSTREAM, stripped + query)
            return
        if any(stripped == p or stripped.startswith(p) for p in API_PREFIXES):
            self._proxy(API_UPSTREAM, stripped + query)
            return

        if self.command not in ("GET", "HEAD"):
            self.send_error(405, "Method Not Allowed")
            return

        # Enforce server-side session gate on protected app HTML pages when remote or SYMON_REQUIRE_AUTH=1
        if mount in PROTECTED_MOUNTS and stripped in ("/", "/index.html"):
            if REQUIRE_AUTH_ENV or self._is_remote_host():
                status = self._check_upstream_auth(mount)
                if status == 401:
                    next_loc = quote(f"{raw_path}{query}", safe="/?=&")
                    self.send_response(302)
                    self.send_header("Location", f"/administration/?next={next_loc}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if status != 200:
                    body = b"<h1>403 Forbidden</h1><p>Your account does not have access to this route. <a href='/administration/'>Return to Administration</a>.</p>"
                    self.send_response(403)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(body)
                    return

        # Route HTML entrypoints cleanly
        if mount == "" and stripped in ("/", ""):
            self._serve_file(PORTAL_DIR / "landing.html")
            return
        if mount == "/administration" and stripped in ("/", "/index.html"):
            self._serve_file(PORTAL_DIR / "administration.html")
            return
        if mount == "/symonchat" and stripped in ("/", "/index.html"):
            self._serve_file(PORTAL_DIR / "symonchat.html")
            return
        if mount in ("/portal", "/symontraining") and stripped in ("/", "/index.html"):
            self._serve_file(PORTAL_DIR / "index.html")
            return

        # Serve static assets (css/*, js/*, etc.)
        self._serve_file(PORTAL_DIR / stripped.lstrip("/"))

    def do_GET(self) -> None:
        self._dispatch()

    def do_HEAD(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_PUT(self) -> None:
        self._dispatch()

    def do_PATCH(self) -> None:
        self._dispatch()

    def do_DELETE(self) -> None:
        self._dispatch()

    def do_OPTIONS(self) -> None:
        self._dispatch()


def main() -> None:
    host = os.environ.get("PORTAL_HOST", "127.0.0.1")
    port = int(os.environ.get("PORTAL_PORT", str(_read_port())))
    server = ThreadingHTTPServer((host, port), PortalHandler)
    print(
        f"Serving SyMoNeuRaL Web on http://{host}:{port} "
        f"(/ landing | /administration/ | /symonchat/ | /symontraining/ | /portal/)",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
