"""The built-in OAuth login application (RFC 8252 native-app flow).

A local, loopback-redirect OAuth 2.0 *authorization-code + PKCE* flow:

  1. Generate a PKCE verifier/challenge and a CSRF ``state``.
  2. Open the user's browser at Kalshi's authorize URL. The user enters their
     credentials ON KALSHI'S PAGE (we never see them) and approves the scopes.
  3. Kalshi redirects to http://127.0.0.1:<port>/callback?code=...&state=...
  4. A one-shot local HTTP server captures the code, then we exchange it at the
     token endpoint for access/refresh tokens.

PKCE means no client secret is required for a public (desktop) client, which is
the correct pattern for a local app like Symon Studio. The exact authorize/token
URLs, client_id and scopes come from your registered Kalshi OAuth application
(see README) — they are configuration, never hard-coded guesses.
"""
from __future__ import annotations

import base64
import hashlib
import os
import threading
import time
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx


@dataclass
class TokenSet:
    access_token: str
    refresh_token: Optional[str]
    expires_at: Optional[float]      # unix seconds
    token_type: str = "Bearer"
    scope: Optional[str] = None


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class _CallbackHandler(BaseHTTPRequestHandler):
    captured: dict = {}

    def do_GET(self):  # noqa: N802
        parsed = urlsplit(self.path)
        if not parsed.path.startswith("/callback"):
            self.send_response(404)
            self.end_headers()
            return
        qs = parse_qs(parsed.query)
        _CallbackHandler.captured = {k: v[0] for k, v in qs.items()}
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        ok = "code" in _CallbackHandler.captured
        body = f"""<!doctype html><html><head><meta charset="utf-8">
<title>symon-trade</title></head>
<body style="font-family:system-ui;background:#0b0f10;color:#e7f6ef;display:flex;
height:100vh;align-items:center;justify-content:center;margin:0">
<div style="text-align:center">
<h2 style="color:#00dd94">{'Authenticated ✓' if ok else 'Authorization failed'}</h2>
<p>{'You can close this tab and return to Symon Studio.' if ok else
   'No authorization code was returned.'}</p>
</div></body></html>"""
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, *_args):  # silence; stdout must stay clean for stdio MCP
        return


def run_login_flow(
    *,
    authorize_url: str,
    token_url: str,
    client_id: str,
    scopes: str = "",
    redirect_port: int = 8731,
    client_secret: Optional[str] = None,
    timeout_s: float = 300.0,
    open_browser: bool = True,
) -> TokenSet:
    """Run the interactive auth-code+PKCE flow and return a :class:`TokenSet`.

    Raises ``RuntimeError`` / ``httpx.HTTPStatusError`` on failure.
    """
    if not (authorize_url and token_url and client_id):
        raise RuntimeError(
            "OAuth is not configured: set KALSHI_OAUTH_AUTHORIZE_URL, "
            "KALSHI_OAUTH_TOKEN_URL and KALSHI_OAUTH_CLIENT_ID from your Kalshi "
            "OAuth application (or use api_key / bearer auth instead)."
        )
    verifier = _b64url(os.urandom(64))
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    state = _b64url(os.urandom(16))

    _CallbackHandler.captured = {}
    server = HTTPServer(("127.0.0.1", redirect_port), _CallbackHandler)
    actual_port = server.server_port
    redirect_uri = f"http://127.0.0.1:{actual_port}/callback"

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if scopes:
        params["scope"] = scopes
    auth_target = f"{authorize_url}?{urlencode(params)}"

    server.timeout = 1.0
    thread = threading.Thread(target=_serve_until_code, args=(server, timeout_s), daemon=True)
    thread.start()

    if open_browser:
        try:
            webbrowser.open(auth_target)
        except Exception:
            pass
    # Caller can also print auth_target for headless copy/paste.
    thread.join(timeout_s + 2)
    server.server_close()

    captured = _CallbackHandler.captured
    _CallbackHandler.captured = {}
    if captured.get("state") != state:
        raise RuntimeError("OAuth state mismatch (possible CSRF); aborting")
    code = captured.get("code")
    if not code:
        raise RuntimeError(f"no authorization code returned: {captured or 'timed out'}")

    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
    }
    if client_secret:
        data["client_secret"] = client_secret
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(token_url, data=data)
        resp.raise_for_status()
        tok = resp.json()
    return _to_tokenset(tok)


def refresh_access_token(
    *, token_url: str, client_id: str, refresh_token: str, client_secret: Optional[str] = None,
    scopes: str = "",
) -> TokenSet:
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    }
    if scopes:
        data["scope"] = scopes
    if client_secret:
        data["client_secret"] = client_secret
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(token_url, data=data)
        resp.raise_for_status()
        tok = resp.json()
    out = _to_tokenset(tok)
    if out.refresh_token is None:
        out.refresh_token = refresh_token  # many servers omit it on refresh
    return out


def _to_tokenset(tok: dict) -> TokenSet:
    expires_in = tok.get("expires_in")
    expires_at = time.time() + float(expires_in) if expires_in else None
    return TokenSet(
        access_token=tok["access_token"],
        refresh_token=tok.get("refresh_token"),
        expires_at=expires_at,
        token_type=tok.get("token_type", "Bearer"),
        scope=tok.get("scope"),
    )


def _serve_until_code(server: HTTPServer, timeout_s: float) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline and "code" not in _CallbackHandler.captured \
            and "error" not in _CallbackHandler.captured:
        server.handle_request()
