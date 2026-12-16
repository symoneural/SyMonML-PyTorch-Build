#!/usr/bin/env python3
"""
portal/flask_app.py — Flask + Waitress Portal Server for SyMoNeuRaL React Frontend
==================================================================================
Serves:
  - /               -> Compiled React (Vite) Landing app (portal/web/dist/index.html)
  - /symonchat/     -> Compiled React (Vite) SymonChat app (portal/web/dist/index.html)
  - /assets/*       -> Compiled Vite JS/CSS assets
  - /administration/ -> Compiled React Administration dashboard
  - /symontraining/  -> Protected SymonTraining React Portal
  - /portal/         -> Protected SyMoNeuRaL React Portal

Same-origin reverse proxy (with unbuffered SSE streaming & full HTTP verb/cookie support):
  - (/<mount>)?/api/*, /v1/*, /health, /docs, /openapi.json, /redoc -> engine/api
  - (/<mount>)?/mcp, /mcp/health, /mcp/*                            -> bridges/mcp-outputs/symon-mcp
"""

from __future__ import annotations

import http.client
import json
import mimetypes
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from flask import Flask, Response, abort, make_response, redirect, request, send_from_directory, stream_with_context

_ORIG_HTTP_CONNECTION = http.client.HTTPConnection
_ORIG_HTTPS_CONNECTION = http.client.HTTPSConnection

PORTAL_DIR = Path(__file__).resolve().parent
STACK_ROOT = PORTAL_DIR.parent
for _p in (str(STACK_ROOT), str(PORTAL_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from shared.ipc import (  # noqa: E402
    get_api_stdio_bridge,
    get_api_uds_bridge,
    get_http_supervisor,
    get_local_transport,
    get_mcp_stdio_bridge,
)

WEB_DIST_DIR = Path(os.environ.get("PORTAL_WEB_DIST_DIR", str(PORTAL_DIR / "web" / "dist")))
API_UPSTREAM_EXPLICIT = bool(os.environ.get("PORTAL_API_UPSTREAM", "").strip())
MCP_UPSTREAM_EXPLICIT = bool(os.environ.get("PORTAL_MCP_UPSTREAM", "").strip())
API_UPSTREAM = os.environ.get("PORTAL_API_UPSTREAM", "http://127.0.0.1:9100").rstrip("/")
MCP_UPSTREAM = os.environ.get("PORTAL_MCP_UPSTREAM", "http://127.0.0.1:9300").rstrip("/")
REQUIRE_AUTH_ENV = os.environ.get("SYMON_REQUIRE_AUTH", "0") == "1"


def _is_thinclient_role() -> bool:
    """When running as stateless Symon_ThinClient, never spawn local API/MCP child processes."""
    return os.environ.get("SYMON_ROLE", "").strip().lower() == "thinclient"
DEFAULT_PORTAL_MAX_CONTENT_BYTES = 25 * 1024 * 1024  # 25 MiB (covers 20 MiB IDE uploads + framing)
PORTAL_MAX_CONTENT_BYTES = max(
    1024,
    int(os.environ.get("SYMON_PORTAL_MAX_BODY_BYTES", str(DEFAULT_PORTAL_MAX_CONTENT_BYTES))),
)
SHARE_WRITE_MAX_BODY_BYTES = 4_000_000  # mirrors engine/api/hooks/chat_share_store.MAX_REQUEST_BYTES

LEGACY_ALIASES = {
    "/overview": "/",
    "/overview/": "/",
    "/home": "/",
    "/home/": "/",
    "/stack": "/architecture/",
    "/stack/": "/architecture/",
    "/chat": "/symonchat/",
    "/chat/": "/symonchat/",
    "/teach": "/learn/",
    "/teach/": "/learn/",
    "/training": "/symontraining/",
    "/training/": "/symontraining/",
    "/admin": "/administration/",
    "/admin/": "/administration/",
    "/minio": "/administration/minio/",
    "/minio/": "/administration/minio/",
    "/s3": "/administration/minio/",
    "/s3/": "/administration/minio/",
    "/checkpoints": "/administration/minio/",
    "/checkpoints/": "/administration/minio/",
    "/design-preview": "/",
    "/design-preview/": "/",
    "/ravencalc": "/calculate/",
    "/ravencalc/": "/calculate/",
}

# Ordered longest-prefix first so sub-mounts (e.g. /administration/minio) match before /administration.
MOUNT_PREFIXES = (
    "/administration/settings",
    "/administration/training",
    "/administration/models",
    "/administration/users",
    "/administration/billing",
    "/administration/routes",
    "/administration/sessions",
    "/administration/feedback",
    "/administration/minio",
    "/administration",
    "/portal/readiness",
    "/portal/system",
    "/portal/advanced",
    "/portal/mcp",
    "/portal/engineering",
    "/portal/models",
    "/portal",
    "/symontraining",
    "/symonchat",
    "/architecture",
    "/gallery",
    "/pricing",
    "/apps",
    "/calculate",
    "/suggest",
    "/terms",
    "/privacy",
    "/learn",
    "/share",
)
PROTECTED_MOUNTS = (
    "/symontraining",
    "/portal/readiness",
    "/portal/system",
    "/portal/advanced",
    "/portal/mcp",
    "/portal/engineering",
    "/portal/models",
    "/portal",
    "/learn",
    "/administration/minio",
    "/administration/settings",
    "/administration/training",
    "/administration/models",
    "/administration/users",
    "/administration/billing",
    "/administration/routes",
    "/administration/sessions",
    "/administration/feedback",
)
REACT_MOUNT_PATHS: tuple[str, ...] = (
    "",
    "/architecture",
    "/gallery",
    "/pricing",
    "/apps",
    "/calculate",
    "/suggest",
    "/terms",
    "/privacy",
    "/symonchat",
    "/learn",
    "/share",
    "/portal",
    "/portal/readiness",
    "/portal/system",
    "/portal/advanced",
    "/portal/mcp",
    "/portal/engineering",
    "/portal/models",
    "/symontraining",
    "/administration",
    "/administration/settings",
    "/administration/training",
    "/administration/models",
    "/administration/users",
    "/administration/billing",
    "/administration/routes",
    "/administration/sessions",
    "/administration/feedback",
    "/administration/minio",
)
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

# Headers the client is NEVER allowed to inject into the upstream request —
# they decide downstream auth lenience (_is_remote_host), cookie Secure flag,
# and the guest-trial IP bucket. Flask forwards /proxies on behalf of the real
# client and sets each of these itself below.
CLIENT_INJECTION_HEADERS = {
    "x-forwarded-host",
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-uri",
    "x-real-ip",
    "forwarded",
}

CSP_HEADER = (
    "default-src 'self'; script-src 'self' https://*.stripe.com; "
    "style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
    "connect-src 'self' https://*.stripe.com https://*.link.com; "
    "frame-src 'self' https://*.stripe.com https://*.link.com; "
    "img-src 'self' data: blob: https://*.stripe.com; "
    "base-uri 'self'; frame-ancestors 'none';"
)

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = PORTAL_MAX_CONTENT_BYTES


@app.errorhandler(413)
def _handle_payload_too_large(_exc: Exception) -> Response:
    return Response(
        json.dumps({"error": "Payload Too Large", "detail": "Request body exceeds the maximum allowed size."}),
        status=413,
        mimetype="application/json",
    )


def _route_max_body_bytes(stripped_path: str) -> int | None:
    if stripped_path == "/api/chat/shares" or stripped_path.startswith("/api/chat/shares/"):
        return SHARE_WRITE_MAX_BODY_BYTES
    return None


def _read_request_body(max_bytes: int | None = None) -> bytes | None:
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    limits = [lim for lim in (app.config.get("MAX_CONTENT_LENGTH"), max_bytes) if lim is not None]
    effective_limit = min(limits) if limits else None
    if effective_limit is not None and request.content_length is not None and request.content_length > effective_limit:
        abort(413)
    if max_bytes is None:
        return request.get_data()
    if request.content_length is not None:
        data = request.get_data()
        if effective_limit is not None and len(data) > effective_limit:
            abort(413)
        return data
    assert effective_limit is not None
    buf = bytearray()
    stream = request.stream
    while True:
        chunk = stream.read(65536)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > effective_limit:
            abort(413)
    return bytes(buf)


@app.after_request
def _add_security_headers(resp: Response) -> Response:
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return resp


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


def _is_remote_host() -> bool:
    host = (request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or "").split(":")[0].strip().lower()
    return bool(host) and host not in ("127.0.0.1", "localhost", "::1")


def _http_client_patched() -> bool:
    return (
        getattr(http.client, "HTTPConnection", None) is not _ORIG_HTTP_CONNECTION
        or getattr(http.client, "HTTPSConnection", None) is not _ORIG_HTTPS_CONNECTION
    )


_TRANSPORT_MODE_LOCK = threading.Lock()
_LAST_API_MODE: str | None = None


def _reconcile_transport_workers(mode: str) -> None:
    """Stop idle workers from a previous transport mode when runtime switch changes."""
    global _LAST_API_MODE
    with _TRANSPORT_MODE_LOCK:
        prev = _LAST_API_MODE
        if prev == mode:
            return
        _LAST_API_MODE = mode
    if prev is None:
        return
    if prev == "http" and mode != "http":
        get_http_supervisor().stop_http_workers()
    elif prev == "stdio" and mode != "stdio":
        get_api_stdio_bridge().close()
    elif prev == "uds" and mode != "uds":
        get_api_uds_bridge().close()


def _use_api_stdio() -> bool:
    if _is_thinclient_role() or API_UPSTREAM_EXPLICIT or _http_client_patched():
        return False
    return get_local_transport() == "stdio"


def _use_api_uds() -> bool:
    if _is_thinclient_role() or API_UPSTREAM_EXPLICIT or _http_client_patched():
        return False
    return get_local_transport() == "uds"


def _use_mcp_stdio() -> bool:
    if _is_thinclient_role() or MCP_UPSTREAM_EXPLICIT or _http_client_patched():
        return False
    # Both pure `stdio` and hybrid `uds` preserve MCP servers on stdio pipes.
    return get_local_transport() != "http"


def _build_forward_headers() -> dict[str, str]:
    # Strip every header the client could use to spoof origin/scheme/IP; this
    # proxy is the trust boundary and MUST set those itself.
    fwd_headers: dict[str, str] = {}
    for k, v in request.headers.items():
        kl = k.lower()
        if kl in HOP_BY_HOP or kl in CLIENT_INJECTION_HEADERS:
            continue
        fwd_headers[k] = v
    fwd_headers["X-Forwarded-For"] = request.remote_addr or "127.0.0.1"
    fwd_headers["X-Forwarded-Host"] = request.host
    fwd_headers["X-Forwarded-Proto"] = request.scheme
    return fwd_headers


def _filter_response_headers(raw_hdrs: list[tuple[str, str]], is_sse: bool) -> list[tuple[str, str]]:
    sse_strip = {"content-length", "content-encoding", "cache-control", "x-accel-buffering"}
    out: list[tuple[str, str]] = []
    for k, v in raw_hdrs:
        kl = k.lower()
        if kl in HOP_BY_HOP or (is_sse and kl in sse_strip):
            continue
        out.append((k, v))
    if is_sse:
        out.append(("Cache-Control", "no-cache"))
        out.append(("X-Accel-Buffering", "no"))
    return out


def _check_upstream_auth(route_slug: str) -> int:
    hdrs: dict[str, str] = {}
    if request.headers.get("Cookie"):
        hdrs["Cookie"] = request.headers["Cookie"]
    if request.headers.get("Authorization"):
        hdrs["Authorization"] = request.headers["Authorization"]
    hdrs["X-Forwarded-For"] = request.remote_addr or "127.0.0.1"
    hdrs["X-Forwarded-Host"] = request.host
    hdrs["X-Forwarded-Proto"] = request.scheme

    if _use_api_stdio():
        _reconcile_transport_workers("stdio")
        return get_api_stdio_bridge().check_auth(route_slug, list(hdrs.items()))
    if _use_api_uds():
        _reconcile_transport_workers("uds")
        return get_api_uds_bridge().check_auth(route_slug, list(hdrs.items()))
    _reconcile_transport_workers("http")

    target_url = (
        API_UPSTREAM
        if (_is_thinclient_role() or API_UPSTREAM_EXPLICIT or _http_client_patched())
        else get_http_supervisor().ensure_api_http_url(API_UPSTREAM)
    )
    parsed = urlsplit(target_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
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


def _proxy_upstream(
    upstream_base: str, target_path_and_query: str, *, max_body_bytes: int | None = None
) -> Response:
    parsed = urlsplit(upstream_base)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection

    body = _read_request_body(max_body_bytes)
    fwd_headers = _build_forward_headers()

    conn = conn_cls(host, port, timeout=300)
    try:
        conn.request(request.method, target_path_and_query, body=body, headers=fwd_headers)
        resp = conn.getresponse()
    except Exception as exc:
        conn.close()
        return Response(
            json.dumps({"error": "Upstream unreachable", "detail": str(exc)}),
            status=502,
            mimetype="application/json",
        )

    ctype = resp.getheader("Content-Type", "")
    is_sse = "text/event-stream" in ctype.lower()
    resp_headers = _filter_response_headers(list(resp.getheaders()), is_sse)

    if is_sse:
        def generate():
            try:
                while True:
                    chunk = resp.read1(256) if hasattr(resp, "read1") else resp.read(256)
                    if not chunk:
                        break
                    yield chunk
            finally:
                conn.close()

        return Response(
            stream_with_context(generate()),
            status=resp.status,
            headers=resp_headers,
            direct_passthrough=True,
        )

    try:
        payload = resp.read()
    finally:
        conn.close()
    return Response(payload, status=resp.status, headers=resp_headers)


def _proxy_api_bridge(bridge: Any, label: str, mode: str, stripped_path: str, query_str: str) -> Response:
    _reconcile_transport_workers(mode)
    body = _read_request_body(_route_max_body_bytes(stripped_path))
    fwd_headers = _build_forward_headers()
    try:
        status, raw_hdrs, chunk_iter = bridge.request_stream(
            method=request.method,
            path=stripped_path,
            query_string=query_str,
            headers=list(fwd_headers.items()),
            body=body,
            client_ip=request.remote_addr or "127.0.0.1",
            timeout=300.0,
        )
    except Exception as exc:
        return Response(
            json.dumps({"error": f"engine/api {label} unreachable", "detail": str(exc)}),
            status=502,
            mimetype="application/json",
        )
    ctype = dict((k.lower(), v) for k, v in raw_hdrs).get("content-type", "")
    is_sse = "text/event-stream" in ctype.lower()
    resp_headers = _filter_response_headers(raw_hdrs, is_sse)
    if is_sse:
        return Response(
            stream_with_context(chunk_iter),
            status=status,
            headers=resp_headers,
            direct_passthrough=True,
        )
    return Response(b"".join(chunk_iter), status=status, headers=resp_headers)


def _proxy_api_stdio(stripped_path: str, query_str: str) -> Response:
    return _proxy_api_bridge(get_api_stdio_bridge(), "stdio", "stdio", stripped_path, query_str)


def _proxy_api_uds(stripped_path: str, query_str: str) -> Response:
    return _proxy_api_bridge(get_api_uds_bridge(), "uds", "uds", stripped_path, query_str)


def _proxy_mcp_stdio(target_path: str) -> Response:
    if request.method == "GET" and target_path == "/mcp/sse":
        def _sse_once():
            yield b"event: endpoint\ndata: /mcp\n\n"
        return Response(
            _sse_once(),
            status=200,
            headers=[("Content-Type", "text/event-stream"), ("Cache-Control", "no-cache")],
        )
    body = _read_request_body()
    try:
        status, doc = get_mcp_stdio_bridge().handle_http_surface(target_path, request.method, body)
        return Response(json.dumps(doc), status=status, mimetype="application/json")
    except Exception as exc:
        return Response(
            json.dumps({"error": "MCP stdio unreachable", "detail": str(exc)}),
            status=502,
            mimetype="application/json",
        )


def _serve_static_file(base_dir: Path, rel_path: str, *, immutable: bool = False) -> Response:
    resolved = (base_dir / rel_path.lstrip("/")).resolve()
    try:
        resolved.relative_to(base_dir.resolve())
    except ValueError:
        return Response("Forbidden", status=403)
    if not resolved.is_file():
        return Response("Not found", status=404)

    resp = make_response(send_from_directory(str(resolved.parent), resolved.name))
    ctype, _ = mimetypes.guess_type(str(resolved))
    if resolved.suffix == ".js":
        resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    elif resolved.suffix == ".css":
        resp.headers["Content-Type"] = "text/css; charset=utf-8"
    elif resolved.suffix == ".html":
        resp.headers["Content-Type"] = "text/html; charset=utf-8"
        resp.headers["Content-Security-Policy"] = CSP_HEADER
        resp.headers["X-Content-Type-Options"] = "nosniff"
    elif ctype:
        resp.headers["Content-Type"] = ctype

    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-cache"
    return resp


def _serve_react_entry(*, status: int = 200) -> Response:
    react_index = WEB_DIST_DIR / "index.html"
    if react_index.is_file():
        resp = _serve_static_file(WEB_DIST_DIR, "index.html", immutable=False)
        resp.status_code = status
        return resp
    return Response(
        json.dumps(
            {
                "error": "react_bundle_missing",
                "detail": "SymonStack React bundle (portal/web/dist/index.html) is not built. Run: make build-web",
            }
        ),
        status=503,
        mimetype="application/json",
    )


def _html_error_page(status: int, title: str, heading: str, message: str) -> Response:
    html = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'/>"
        f"<title>{title} — SyMoNeuRaL</title>"
        "<style>"
        "body{margin:0;min-height:100dvh;display:grid;place-items:center;padding:20px;"
        "background:#131418;color:#f5f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}"
        ".card{max-width:440px;width:100%;background:#1b1d23;border:1px solid #2c303a;"
        "border-radius:14px;padding:22px;}"
        "h1{margin:0 0 8px;font-size:20px;}p{margin:0 0 16px;color:#a0a5b1;font-size:14px;line-height:1.5;}"
        ".row{display:flex;gap:8px;flex-wrap:wrap;}"
        "a{display:inline-flex;align-items:center;min-height:44px;padding:0 14px;border-radius:10px;"
        "text-decoration:none;font-size:14px;font-weight:500;border:1px solid #353a47;color:#f5f5f7;background:#242730;}"
        "a.primary{background:#e2e2e8;color:#131418;border-color:#e2e2e8;}"
        "</style></head><body><main class='card'>"
        f"<h1>{heading}</h1><p>{message}</p>"
        "<div class='row'>"
        "<a class='primary' href='/apps/'>Symon Portal</a>"
        "<a href='/'>Overview</a>"
        "<a href='/symonchat/'>SymonChat</a>"
        "</div></main></body></html>"
    )
    resp = Response(html, status=status, mimetype="text/html")
    resp.headers["Content-Security-Policy"] = CSP_HEADER
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


def _serve_not_found() -> Response:
    react_index = WEB_DIST_DIR / "index.html"
    if react_index.is_file():
        return _serve_react_entry(status=404)
    return _html_error_page(
        404,
        "404 Not Found",
        "Page not found",
        "This path does not match a SyMoNeuRaL page. Use Overview or SymonChat below.",
    )


# Set both in the service environment to turn Universal Links on. xtool-signed builds carry a prefixed
# bundle ID (e.g. XTL-5203E7BA.com.symonsays.control): list the ID the installed app actually has.
DEFAULT_AASA_BUNDLE_IDS = ("com.symonsays.control",)
_APPLE_TEAM_ID_RE = re.compile(r"^[A-Z0-9]{10}$")


def build_apple_app_site_association() -> dict[str, Any] | None:
    """Build the Apple App Site Association (AASA) manifest, scoped strictly to /share/*.

    Returns None until SYMON_APPLE_TEAM_ID holds a real 10-character Team ID, so the site never
    publishes a placeholder app ID.
    """
    team_id = os.environ.get("SYMON_APPLE_TEAM_ID", "").strip()
    if not _APPLE_TEAM_ID_RE.match(team_id):
        return None
    raw_bundles = os.environ.get("SYMON_AASA_BUNDLE_IDS", "")
    bundle_ids = [b.strip() for b in raw_bundles.split(",") if b.strip()] if raw_bundles.strip() else list(DEFAULT_AASA_BUNDLE_IDS)
    app_ids = [f"{team_id}.{bid}" for bid in bundle_ids]
    return {
        "applinks": {
            "details": [
                {
                    "appIDs": app_ids,
                    "components": [
                        {
                            "/": "/share/*",
                            "comment": "Matches read-only shared SymonChat links only",
                        }
                    ],
                }
            ]
        }
    }


@app.route("/.well-known/apple-app-site-association", methods=["GET", "HEAD"])
def apple_app_site_association() -> Response:
    doc = build_apple_app_site_association()
    if doc is None:
        return _serve_not_found()
    payload = json.dumps(doc, separators=(",", ":"))
    resp = Response(payload, status=200, mimetype="application/json")
    resp.headers["Cache-Control"] = "public, max-age=300"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@app.route("/", defaults={"subpath": ""}, methods=ALL_METHODS)
@app.route("/<path:subpath>", methods=ALL_METHODS)
def dispatch(subpath: str) -> Response:
    raw_path = "/" + subpath if subpath else "/"
    query = f"?{request.query_string.decode('utf-8', 'ignore')}" if request.query_string else ""

    if request.method in ("GET", "HEAD") and raw_path in LEGACY_ALIASES:
        return redirect(f"{LEGACY_ALIASES[raw_path]}{query}", code=301)

    if raw_path in MOUNT_PREFIXES and request.method in ("GET", "HEAD"):
        return redirect(f"{raw_path}/{query}", code=301)
    if (
        raw_path.startswith("/portal/models/")
        and not raw_path.endswith("/")
        and Path(raw_path).suffix == ""
        and request.method in ("GET", "HEAD")
    ):
        return redirect(f"{raw_path}/{query}", code=301)

    mount, stripped = _split_mount(raw_path)

    # Reverse proxy MCP & Engine API requests from root OR any mount prefix.
    # MCP tools include `sync_minio_artifact`, which can push/pull checkpoints
    # via a subprocess, and `teach_correction`, which can request a live weight
    # update. Gate the whole /mcp* surface behind the same owner/admin session
    # gate /symontraining uses — on a remote host or with SYMON_REQUIRE_AUTH=1,
    # a missing or customer-role session is refused BEFORE the request reaches
    # the bridge. Loopback with auth off keeps the dev-ergonomic open path.
    if stripped == "/mcp/health" or stripped == "/mcp" or stripped.startswith("/mcp/"):
        if REQUIRE_AUTH_ENV or _is_remote_host():
            mcp_auth_status = _check_upstream_auth("/symontraining")
            if mcp_auth_status == 401:
                return Response(
                    '{"error":"Unauthorized","detail":"Sign in at /administration/ to access /mcp."}',
                    status=401,
                    mimetype="application/json",
                )
            if mcp_auth_status != 200:
                return Response(
                    '{"error":"Forbidden","detail":"Admin-only route."}',
                    status=403,
                    mimetype="application/json",
                )
        target = "/health" if stripped == "/mcp/health" else stripped
        if _use_mcp_stdio():
            return _proxy_mcp_stdio(target)
        mcp_url = (
            MCP_UPSTREAM
            if (_is_thinclient_role() or MCP_UPSTREAM_EXPLICIT or _http_client_patched())
            else get_http_supervisor().ensure_mcp_http_url(MCP_UPSTREAM)
        )
        return _proxy_upstream(mcp_url, target + query)
    if any(stripped == p or stripped.startswith(p) for p in API_PREFIXES):
        if _use_api_stdio():
            return _proxy_api_stdio(stripped, query.lstrip("?"))
        if _use_api_uds():
            return _proxy_api_uds(stripped, query.lstrip("?"))
        _reconcile_transport_workers("http")
        api_url = (
            API_UPSTREAM
            if (_is_thinclient_role() or API_UPSTREAM_EXPLICIT or _http_client_patched())
            else get_http_supervisor().ensure_api_http_url(API_UPSTREAM)
        )
        return _proxy_upstream(api_url, stripped + query, max_body_bytes=_route_max_body_bytes(stripped))

    if request.method not in ("GET", "HEAD"):
        return Response("Method Not Allowed", status=405)

    # Staged opt-in strict server-side grant gate for direct local app URLs
    # (default OFF to preserve existing live contracts until operator review).
    if (
        os.environ.get("SYMON_PORTAL_ENFORCE_LOCAL_GRANTS", "0") == "1"
        and mount in ("/ravencalc", "/calculate")
        and not stripped.startswith("/assets/")
    ):
        status = _check_upstream_auth("/ravencalc")
        if status == 401:
            next_loc = quote(f"{raw_path}{query}", safe="/?=&")
            return redirect(f"/symonchat/?auth=signin&next={next_loc}", code=302)
        if status != 200:
            return _html_error_page(
                403,
                "403 Forbidden",
                "App not enabled",
                "RavenCalc is not currently assigned to your account. Return to Symon Portal to view your apps.",
            )

    # Server-side session gate for protected routes (gates all non-asset paths under PROTECTED_MOUNTS)
    if mount in PROTECTED_MOUNTS and not stripped.startswith("/assets/"):
        if REQUIRE_AUTH_ENV or _is_remote_host():
            status = _check_upstream_auth(mount)
            if status == 401:
                next_loc = quote(f"{raw_path}{query}", safe="/?=&")
                return redirect(f"/administration/?next={next_loc}", code=302)
            if status != 200:
                return _html_error_page(
                    403,
                    "403 Forbidden",
                    "Access denied",
                    "Your current account does not have permission to view this page.",
                )

    # Vite built assets (/assets/* or /<mount>/assets/* or nested /portal/models/<id>/assets/*)
    if stripped.startswith("/assets/"):
        return _serve_static_file(WEB_DIST_DIR, stripped, immutable=True)
    if "/assets/" in stripped:
        asset_sub = stripped[stripped.index("/assets/") :]
        return _serve_static_file(WEB_DIST_DIR, asset_sub, immutable=True)

    # React surfaces (including unified Portal, Symon Portal /apps/<id> deep links, Per-Model Monitor & Admin SPA)
    sub_seg = stripped.strip("/")
    is_model_monitor_route = mount == "/portal/models" and (
        stripped in ("/", "", "/index.html") or bool(re.fullmatch(r"[a-z0-9._-]+", sub_seg))
    )
    is_app_portal_deeplink = mount == "/apps" and bool(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", sub_seg))
    if mount == "/share":
        # Shared chats: /share/<22-char id>/ only. Kept out of search engines, and the link never leaks
        # through the Referer header when a reader follows a link in the conversation.
        if not re.fullmatch(r"[A-Za-z0-9_-]{22}", sub_seg):
            return _serve_not_found()
        resp = _serve_react_entry()
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp
    if mount in REACT_MOUNT_PATHS and (
        stripped in ("/", "", "/index.html") or is_model_monitor_route or is_app_portal_deeplink
    ):
        return _serve_react_entry()

    # Static assets bundled in portal/web/dist/ (e.g. gallery images, favicons)
    if Path(raw_path).suffix.lower() in (".png", ".svg", ".ico", ".jpg", ".jpeg", ".webp", ".woff2", ".map"):
        if (WEB_DIST_DIR / raw_path.lstrip("/")).is_file():
            return _serve_static_file(WEB_DIST_DIR, raw_path)
        return _serve_static_file(WEB_DIST_DIR, stripped)

    # Unknown browser path -> honest 404 Not Found
    return _serve_not_found()


def main() -> None:
    host = os.environ.get("PORTAL_HOST", "127.0.0.1")
    port = int(os.environ.get("PORTAL_PORT", str(_read_port())))
    print(
        f"Serving SyMoNeuRaL Flask + React Web on http://{host}:{port} "
        f"(/ React Landing | /symonchat/ React Chat | /administration/ | /symontraining/)",
        flush=True,
    )
    from waitress import serve

    # send_bytes=1 guarantees Waitress flushes SSE token chunks immediately without buffering.
    # Trust X-Forwarded-* from loopback (local Caddy reverse proxy) so remote Host detection
    # and secure cookie headers are preserved rather than stripped by Waitress 3.x defaults.
    serve(
        app,
        host=host,
        port=port,
        threads=16,
        send_bytes=1,
        trusted_proxy="127.0.0.1",
        trusted_proxy_headers={"x-forwarded-for", "x-forwarded-host", "x-forwarded-proto"},
    )


if __name__ == "__main__":
    main()
