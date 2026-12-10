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
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import quote, urlsplit

from flask import Flask, Response, make_response, redirect, request, send_from_directory, stream_with_context

PORTAL_DIR = Path(__file__).resolve().parent
WEB_DIST_DIR = Path(os.environ.get("PORTAL_WEB_DIST_DIR", str(PORTAL_DIR / "web" / "dist")))
API_UPSTREAM = os.environ.get("PORTAL_API_UPSTREAM", "http://127.0.0.1:9100").rstrip("/")
MCP_UPSTREAM = os.environ.get("PORTAL_MCP_UPSTREAM", "http://127.0.0.1:9300").rstrip("/")
REQUIRE_AUTH_ENV = os.environ.get("SYMON_REQUIRE_AUTH", "0") == "1"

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
    "/administration/minio",
    "/administration",
    "/portal/readiness",
    "/portal/system",
    "/portal/advanced",
    "/portal/mcp",
    "/portal/models",
    "/portal",
    "/symontraining",
    "/symonchat",
    "/architecture",
    "/gallery",
    "/pricing",
    "/learn",
)
PROTECTED_MOUNTS = (
    "/symontraining",
    "/portal/readiness",
    "/portal/system",
    "/portal/advanced",
    "/portal/mcp",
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
)
REACT_MOUNT_PATHS: tuple[str, ...] = (
    "",
    "/architecture",
    "/gallery",
    "/pricing",
    "/symonchat",
    "/learn",
    "/portal",
    "/portal/readiness",
    "/portal/system",
    "/portal/advanced",
    "/portal/mcp",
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
    "style-src 'self' 'unsafe-inline'; connect-src 'self' https://*.stripe.com https://*.link.com; "
    "frame-src 'self' https://*.stripe.com https://*.link.com; img-src 'self' data: https://*.stripe.com;"
)

app = Flask(__name__, static_folder=None)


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


def _check_upstream_auth(route_slug: str) -> int:
    parsed = urlsplit(API_UPSTREAM)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    hdrs: dict[str, str] = {}
    if request.headers.get("Cookie"):
        hdrs["Cookie"] = request.headers["Cookie"]
    if request.headers.get("Authorization"):
        hdrs["Authorization"] = request.headers["Authorization"]
    # Forward the same canonical X-Forwarded-* we set on proxied requests, so
    # the upstream auth check sees real remote IP/scheme/host rather than
    # 127.0.0.1 for every call.
    hdrs["X-Forwarded-For"] = request.remote_addr or "127.0.0.1"
    hdrs["X-Forwarded-Host"] = request.host
    hdrs["X-Forwarded-Proto"] = request.scheme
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


def _proxy_upstream(upstream_base: str, target_path_and_query: str) -> Response:
    parsed = urlsplit(upstream_base)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection

    body = request.get_data() if request.method in ("POST", "PUT", "PATCH", "DELETE") else None
    fwd_headers: dict[str, str] = {}
    # Strip every header the client could use to spoof origin/scheme/IP; this
    # proxy is the trust boundary and MUST set those itself. Upstream relies on
    # these for _is_remote_host, cookie Secure, and the guest-trial IP bucket.
    for k, v in request.headers.items():
        kl = k.lower()
        if kl in HOP_BY_HOP or kl in CLIENT_INJECTION_HEADERS:
            continue
        fwd_headers[k] = v
    fwd_headers["X-Forwarded-For"] = request.remote_addr or "127.0.0.1"
    fwd_headers["X-Forwarded-Host"] = request.host  # Flask-canonical, not raw Host
    fwd_headers["X-Forwarded-Proto"] = request.scheme

    conn = conn_cls(host, port, timeout=180)
    try:
        conn.request(request.method, target_path_and_query, body=body, headers=fwd_headers)
        resp = conn.getresponse()
    except Exception as exc:
        conn.close()
        return Response(
            f'{{"error":"Upstream unreachable","detail":"{exc}"}}',
            status=502,
            mimetype="application/json",
        )

    ctype = resp.getheader("Content-Type", "")
    is_sse = "text/event-stream" in ctype.lower()
    # On the SSE branch we also strip Content-Encoding (gzip would make the
    # delta stream decode to garbage) and Cache-Control / X-Accel-Buffering
    # from upstream — we are about to set canonical values and don't want
    # duplicates.
    sse_strip = {"content-length", "content-encoding", "cache-control", "x-accel-buffering"}
    resp_headers: list[tuple[str, str]] = []
    for k, v in resp.getheaders():
        kl = k.lower()
        if kl in HOP_BY_HOP or (is_sse and kl in sse_strip):
            continue
        resp_headers.append((k, v))

    if is_sse:
        resp_headers.append(("Cache-Control", "no-cache"))
        resp_headers.append(("X-Accel-Buffering", "no"))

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
        "<a class='primary' href='/'>Overview</a>"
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
        return _proxy_upstream(MCP_UPSTREAM, target + query)
    if any(stripped == p or stripped.startswith(p) for p in API_PREFIXES):
        return _proxy_upstream(API_UPSTREAM, stripped + query)

    if request.method not in ("GET", "HEAD"):
        return Response("Method Not Allowed", status=405)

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

    # React surfaces (including unified Portal, Per-Model Monitor & Admin SPA)
    sub_seg = stripped.strip("/")
    is_model_monitor_route = mount == "/portal/models" and (
        stripped in ("/", "", "/index.html") or bool(re.fullmatch(r"[a-z0-9._-]+", sub_seg))
    )
    if mount in REACT_MOUNT_PATHS and (
        stripped in ("/", "", "/index.html") or is_model_monitor_route
    ):
        return _serve_react_entry()

    # Static assets bundled in portal/web/dist/ (e.g. gallery images, favicons)
    if Path(stripped).suffix in (".png", ".svg", ".ico", ".jpg", ".webp", ".woff2", ".map"):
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
