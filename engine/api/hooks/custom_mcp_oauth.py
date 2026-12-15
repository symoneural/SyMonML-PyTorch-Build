"""OAuth 2.1 public client for user-added remote MCP servers (MCP authorization spec).

Flow implemented:
  1. Protected Resource Metadata discovery (RFC 9728): path-specific well-known URL first, then root,
     or the `resource_metadata` hint from a `WWW-Authenticate` challenge.
  2. Authorization Server Metadata discovery (RFC 8414 / OIDC), with strict issuer matching.
  3. Client identification by Client ID Metadata Document (CIMD): our `client_id` is the HTTPS URL of a
     JSON document SymonStack serves publicly, so no client secret or registration is needed.
  4. Authorization Code + PKCE (S256 only), `state`, RFC 8707 `resource` indicator, `iss` validation.
  5. Token exchange, refresh and best-effort revocation as a public client (`token_endpoint_auth_method=none`).

Network safety: every URL is checked by an SSRF guard before use, redirects are refused (so a 3xx cannot
pivot a request onto an internal address), responses are size-capped, and only HTTPS is accepted in
production.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from engine.api.hooks.open_mcp_security import is_safe_public_url

CLIENT_METADATA_PATH = "/api/mcp/oauth/client-metadata.json"
CALLBACK_PATH = "/api/mcp/oauth/callback"
DEFAULT_PUBLIC_BASE_URL = "https://symoneural.com"
CLIENT_NAME = "SyMoNeuRaL"
MAX_RESPONSE_BYTES = 1_048_576
USER_AGENT = "SymonStack-CustomMCP/1.0 (+https://symoneural.com)"

_WWW_AUTH_PARAM_RE = re.compile(r'(\w+)="([^"]*)"')

UrlGuard = Callable[[str], "tuple[bool, str]"]


class OAuthError(RuntimeError):
    """A discovery, authorization or token step failed; the message is safe to show the user."""


def public_base_url() -> str:
    return os.environ.get("SYMON_PUBLIC_BASE_URL", DEFAULT_PUBLIC_BASE_URL).rstrip("/")


def client_id_url(base: str | None = None) -> str:
    return f"{(base or public_base_url()).rstrip('/')}{CLIENT_METADATA_PATH}"


def redirect_uri(base: str | None = None) -> str:
    return f"{(base or public_base_url()).rstrip('/')}{CALLBACK_PATH}"


def client_metadata_document(base: str | None = None) -> dict[str, Any]:
    """The CIMD JSON served at `client_id_url()`; its `client_id` must equal the URL it is served from."""
    b = (base or public_base_url()).rstrip("/")
    return {
        "client_id": client_id_url(b),
        "client_name": CLIENT_NAME,
        "client_uri": f"{b}/",
        "redirect_uris": [redirect_uri(b)],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


def new_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def parse_www_authenticate(header: str) -> dict[str, str]:
    return {k.lower(): v for k, v in _WWW_AUTH_PARAM_RE.findall(header or "")}


def _strip_slash(url: str) -> str:
    return url[:-1] if url.endswith("/") else url


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class SafeHttp:
    """Minimal HTTP client: SSRF-guarded, redirect-refusing, size-capped."""

    def __init__(self, *, url_guard: UrlGuard | None = None, require_https: bool = True, timeout: float = 15.0) -> None:
        self.url_guard = url_guard or is_safe_public_url
        self.require_https = require_https
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect())

    def check_url(self, url: str) -> str:
        parsed = urllib.parse.urlparse(str(url or "").strip())
        if self.require_https and parsed.scheme != "https":
            raise OAuthError(f"Only HTTPS URLs are allowed: {url}")
        if parsed.username or parsed.password or parsed.fragment:
            raise OAuthError("URLs must not contain credentials or a fragment.")
        ok, reason = self.url_guard(url)
        if not ok:
            raise OAuthError(f"Blocked URL: {reason}")
        return url

    def request(
        self, method: str, url: str, *, headers: dict[str, str] | None = None, data: bytes | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        self.check_url(url)
        hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                body = resp.read(MAX_RESPONSE_BYTES + 1)
                status, resp_headers = resp.status, {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            body = exc.read(MAX_RESPONSE_BYTES + 1) if exc.fp else b""
            status, resp_headers = exc.code, {k.lower(): v for k, v in (exc.headers or {}).items()}
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise OAuthError(f"Could not reach {urllib.parse.urlparse(url).netloc}: {exc}") from exc
        if len(body) > MAX_RESPONSE_BYTES:
            raise OAuthError("Response too large.")
        return status, resp_headers, body

    def get_json(self, url: str) -> dict[str, Any] | None:
        status, _h, body = self.request("GET", url, headers={"Accept": "application/json"})
        if status != 200:
            return None
        try:
            obj = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return obj if isinstance(obj, dict) else None

    def post_form(self, url: str, fields: dict[str, str]) -> tuple[int, dict[str, Any]]:
        body = urllib.parse.urlencode({k: v for k, v in fields.items() if v}).encode("ascii")
        status, _h, raw = self.request(
            "POST",
            url,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            data=body,
        )
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = {}
        return status, parsed if isinstance(parsed, dict) else {}


def protected_resource_metadata_urls(resource_url: str, hint: str | None = None) -> list[str]:
    p = urllib.parse.urlparse(resource_url)
    origin = f"{p.scheme}://{p.netloc}"
    path = p.path.rstrip("/")
    urls = [hint] if hint else []
    if path:
        urls.append(f"{origin}/.well-known/oauth-protected-resource{path}")
    urls.append(f"{origin}/.well-known/oauth-protected-resource")
    return urls


def authorization_server_metadata_urls(issuer: str) -> list[str]:
    p = urllib.parse.urlparse(issuer)
    origin = f"{p.scheme}://{p.netloc}"
    path = p.path.rstrip("/")
    if path:
        return [
            f"{origin}/.well-known/oauth-authorization-server{path}",
            f"{origin}/.well-known/openid-configuration{path}",
            f"{_strip_slash(issuer)}/.well-known/openid-configuration",
        ]
    return [f"{origin}/.well-known/oauth-authorization-server", f"{origin}/.well-known/openid-configuration"]


def discover_protected_resource(http: SafeHttp, resource_url: str, hint: str | None = None) -> dict[str, Any] | None:
    """Return the server's Protected Resource Metadata, or None if it advertises no OAuth."""
    target = _strip_slash(resource_url)
    for url in protected_resource_metadata_urls(resource_url, hint):
        meta = http.get_json(url)
        if not meta:
            continue
        resource = _strip_slash(str(meta.get("resource") or ""))
        servers = [s for s in (meta.get("authorization_servers") or []) if isinstance(s, str) and s]
        if not resource or not servers:
            continue
        if not (target == resource or target.startswith(resource + "/")):
            raise OAuthError(f"Protected resource metadata names a different resource ({resource}).")
        return {
            "resource": str(meta["resource"]),
            "authorization_servers": servers,
            "scopes_supported": [s for s in (meta.get("scopes_supported") or []) if isinstance(s, str)],
        }
    return None


def discover_authorization_server(http: SafeHttp, issuer: str) -> dict[str, Any]:
    for url in authorization_server_metadata_urls(issuer):
        meta = http.get_json(url)
        if not meta:
            continue
        if _strip_slash(str(meta.get("issuer") or "")) != _strip_slash(issuer):
            raise OAuthError("Authorization server metadata issuer does not match.")
        for key in ("authorization_endpoint", "token_endpoint"):
            if not meta.get(key):
                raise OAuthError(f"Authorization server metadata is missing {key}.")
            http.check_url(str(meta[key]))
        if "S256" not in (meta.get("code_challenge_methods_supported") or []):
            raise OAuthError("Authorization server does not support PKCE S256; refusing to connect.")
        if meta.get("client_id_metadata_document_supported") is not True:
            raise OAuthError(
                "This server needs a pre-registered OAuth client. SymonStack identifies itself with a "
                "Client ID Metadata Document, which this server does not support."
            )
        if "none" not in (meta.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]):
            raise OAuthError("Authorization server does not accept public clients.")
        return meta
    raise OAuthError(f"Could not find authorization server metadata for {issuer}.")


def discover_oauth(http: SafeHttp, resource_url: str, hint: str | None = None) -> dict[str, Any] | None:
    """Full discovery. Returns the persisted OAuth config, or None if the server uses no OAuth."""
    prm = discover_protected_resource(http, resource_url, hint)
    if prm is None:
        return None
    issuer = prm["authorization_servers"][0]
    asm = discover_authorization_server(http, issuer)
    scopes = prm["scopes_supported"] or [s for s in (asm.get("scopes_supported") or []) if isinstance(s, str)]
    return {
        "resource": prm["resource"],
        "issuer": str(asm["issuer"]),
        "authorization_endpoint": str(asm["authorization_endpoint"]),
        "token_endpoint": str(asm["token_endpoint"]),
        "revocation_endpoint": str(asm.get("revocation_endpoint") or ""),
        "iss_parameter_supported": bool(asm.get("authorization_response_iss_parameter_supported")),
        "scopes": scopes,
    }


def build_authorization_url(oauth: dict[str, Any], *, state: str, code_challenge: str, base: str | None = None) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id_url(base),
        "redirect_uri": redirect_uri(base),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "resource": oauth["resource"],
    }
    if oauth.get("scopes"):
        params["scope"] = " ".join(oauth["scopes"])
    sep = "&" if "?" in oauth["authorization_endpoint"] else "?"
    return f"{oauth['authorization_endpoint']}{sep}{urllib.parse.urlencode(params)}"


def validate_callback_issuer(oauth: dict[str, Any], iss: str | None) -> None:
    """RFC 9207: if the server sends `iss` (or promises to), it must equal the discovered issuer."""
    if iss:
        if _strip_slash(iss) != _strip_slash(oauth["issuer"]):
            raise OAuthError("Authorization response came from an unexpected issuer.")
    elif oauth.get("iss_parameter_supported"):
        raise OAuthError("Authorization response is missing the issuer parameter.")


def _token_result(status: int, payload: dict[str, Any]) -> dict[str, Any]:
    if status != 200 or not payload.get("access_token"):
        err = payload.get("error_description") or payload.get("error") or f"HTTP {status}"
        raise OAuthError(f"Token request failed: {err}")
    if str(payload.get("token_type") or "bearer").lower() != "bearer":
        raise OAuthError("Server issued a non-Bearer token.")
    return payload


def exchange_code(http: SafeHttp, oauth: dict[str, Any], *, code: str, code_verifier: str, base: str | None = None) -> dict[str, Any]:
    status, payload = http.post_form(
        oauth["token_endpoint"],
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri(base),
            "client_id": client_id_url(base),
            "code_verifier": code_verifier,
            "resource": oauth["resource"],
        },
    )
    return _token_result(status, payload)


def refresh_tokens(http: SafeHttp, oauth: dict[str, Any], *, refresh_token: str, base: str | None = None) -> dict[str, Any]:
    status, payload = http.post_form(
        oauth["token_endpoint"],
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id_url(base),
            "resource": oauth["resource"],
        },
    )
    return _token_result(status, payload)


def revoke_token(http: SafeHttp, oauth: dict[str, Any], *, token: str, hint: str, base: str | None = None) -> bool:
    endpoint = oauth.get("revocation_endpoint")
    if not endpoint or not token:
        return False
    try:
        status, _ = http.post_form(endpoint, {"token": token, "token_type_hint": hint, "client_id": client_id_url(base)})
    except OAuthError:
        return False
    return status == 200
