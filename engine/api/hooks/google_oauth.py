# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Google OAuth 2.0 / OpenID Connect (PKCE S256) authentication adapter for SymonStack.

Zero external dependencies (Python stdlib urllib + hashlib + base64).
Conforms to OAuth 2.1 / RFC 7636 (PKCE S256) + OpenID Connect Core 1.0:
  - Least-privilege scopes (`openid email profile`); access token stays in RAM strictly
    for the userinfo fetch and is never persisted.
  - Strictly enforces `email_verified is True` and binds to Google's immutable `sub` ID.
  - Live `0600` config reload from `~/.config/symon/google_oauth.env` (or `os.environ`).
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from engine.api.hooks.auth_crypto import normalize_email
from engine.api.hooks.github_oauth import OAuthError
from engine.api.hooks.runtime_env_store import read_runtime_env_file, resolve_setting

GOOGLE_PROVIDER = "google"
GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_SCOPE = "openid email profile"
USER_AGENT = "SyMoNeuRaL-Auth/1.0"


@dataclass(frozen=True)
class GoogleOAuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    owner_emails: frozenset[str]
    public_base_url: str

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)


def generate_pkce_pair() -> tuple[str, str]:
    """Generate an RFC 7636 PKCE S256 `(code_verifier, code_challenge)` pair."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def load_google_oauth_config() -> GoogleOAuthConfig:
    """Read Google OAuth credentials from live 0600 runtime env file or process environment."""
    fv = read_runtime_env_file("google_oauth.env")
    client_id = resolve_setting(fv, "SYMON_GOOGLE_OAUTH_CLIENT_ID")
    client_secret = resolve_setting(fv, "SYMON_GOOGLE_OAUTH_CLIENT_SECRET")
    redirect_uri = resolve_setting(fv, "SYMON_GOOGLE_OAUTH_REDIRECT_URI")
    public_base_url = resolve_setting(fv, "SYMON_PUBLIC_BASE_URL").rstrip("/")
    raw_owners = resolve_setting(fv, "SYMON_GOOGLE_OWNER_EMAILS")
    owners: set[str] = set()
    for tok in raw_owners.split(","):
        clean = tok.strip().lower()
        if clean and "@" in clean:
            owners.add(clean)
    return GoogleOAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        owner_emails=frozenset(owners),
        public_base_url=public_base_url,
    )


def resolve_google_redirect_uri(cfg: GoogleOAuthConfig, *, scheme: str, host: str) -> str:
    if cfg.redirect_uri:
        return cfg.redirect_uri
    if cfg.public_base_url:
        return f"{cfg.public_base_url}/api/auth/google/callback"
    clean_host = (host or "127.0.0.1:8000").strip()
    clean_scheme = "https" if (scheme or "").lower() == "https" else "http"
    return f"{clean_scheme}://{clean_host}/api/auth/google/callback"


def build_google_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_SCOPE,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
    )
    return f"{GOOGLE_AUTHORIZE_URL}?{params}"


def exchange_google_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    code_verifier: str = "",
    timeout: float = 15.0,
) -> str:
    """Exchange a Google authorization code + PKCE verifier for a short-lived access token."""
    form: dict[str, str] = {
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    if code_verifier:
        form["code_verifier"] = code_verifier
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        GOOGLE_TOKEN_URL,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise OAuthError(f"Google token exchange failed (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OAuthError("Unable to reach Google for OAuth sign-in.") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OAuthError("Google returned an invalid token response.") from exc
    if not isinstance(data, dict) or data.get("error"):
        err_desc = str((data or {}).get("error_description") or (data or {}).get("error") or "OAuth exchange failed")
        raise OAuthError(f"Google sign-in failed: {err_desc[:160]}")
    access_token = str(data.get("access_token") or "").strip()
    if not access_token:
        raise OAuthError("Google did not return an access token.")
    return access_token


def fetch_google_identity(access_token: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Fetch immutable Google `sub` and verified email address via OIDC userinfo."""
    req = urllib.request.Request(
        GOOGLE_USERINFO_URL,
        method="GET",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise OAuthError(f"Google profile lookup failed (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OAuthError("Unable to reach Google profile service.") from exc

    try:
        profile = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OAuthError("Google returned an invalid profile payload.") from exc
    if not isinstance(profile, dict):
        raise OAuthError("Google returned an unexpected profile response.")

    sub = str(profile.get("sub") or "").strip()
    if not sub:
        raise OAuthError("Google profile did not include an account identifier.")

    verified_emails: list[str] = []
    if profile.get("email_verified") is True and profile.get("email"):
        try:
            verified_emails.append(normalize_email(str(profile["email"])))
        except ValueError:
            pass

    display_name = str(profile.get("name") or profile.get("email") or "").strip()
    return {
        "provider_user_id": sub,
        "login": verified_emails[0] if verified_emails else display_name,
        "name": display_name,
        "verified_emails": verified_emails,
    }
