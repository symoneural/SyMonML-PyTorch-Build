# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""GitHub OAuth 2.0 authentication & account-linking service for SymonStack.

Zero external dependencies (Python stdlib urllib + sqlite3 via AuthAccessHook).

Security invariants:
  - Least-privilege scope (`read:user user:email`); GitHub access token stays in RAM
    strictly for profile/email fetch and is never persisted.
  - Only GitHub-verified email addresses (`verified is True`) are eligible for account
    matching or customer auto-provisioning.
  - CSRF protection combines an atomic single-use DB state hash (`oauth_states`) with an
    `HttpOnly; SameSite=Lax` companion nonce cookie (`symon_oauth_nonce`).
  - Redirect targets (`next_path`) and native app callback URIs (`mobile_redirect_uri`)
    are strictly validated against explicit allowlists (zero open redirects).
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from engine.api.hooks.auth_crypto import normalize_email, sha256_hex
from engine.api.hooks.auth_schema import (
    OAUTH_EXCHANGE_TTL_SECONDS,
    OAUTH_STATE_TTL_SECONDS,
)
from engine.api.hooks.runtime_env_store import read_runtime_env_file, resolve_setting

GITHUB_PROVIDER = "github"
GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_USER_URL = "https://api.github.com/user"
GITHUB_EMAILS_URL = "https://api.github.com/user/emails"
GITHUB_MANIFEST_CONVERSION_URL = "https://api.github.com/app-manifests/{code}/conversions"
GITHUB_SCOPE = "read:user user:email"
USER_AGENT = "SyMoNeuRaL-Auth/1.0"

ALLOWED_MOBILE_REDIRECT_URIS = frozenset({
    "symoncontrol://oauth/callback",
    "symoneural://oauth/callback",
})

_ROLE_PRIORITY = {"owner": 0, "admin": 1, "member": 2, "customer": 3}


class OAuthError(RuntimeError):
    """Structured OAuth configuration, verification, or exchange error."""


@dataclass(frozen=True)
class GitHubOAuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    owner_logins: frozenset[str]
    public_base_url: str

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self.client_secret)


def load_github_oauth_config() -> GitHubOAuthConfig:
    """Read GitHub OAuth credentials from live 0600 runtime env file or process environment."""
    fv = read_runtime_env_file("github_oauth.env")
    client_id = resolve_setting(fv, "SYMON_GITHUB_OAUTH_CLIENT_ID")
    client_secret = resolve_setting(fv, "SYMON_GITHUB_OAUTH_CLIENT_SECRET")
    redirect_uri = resolve_setting(fv, "SYMON_GITHUB_OAUTH_REDIRECT_URI")
    public_base_url = resolve_setting(fv, "SYMON_PUBLIC_BASE_URL").rstrip("/")
    raw_owners = resolve_setting(fv, "SYMON_GITHUB_OWNER_LOGINS")
    owner_logins = frozenset(
        tok.strip().lower().lstrip("@")
        for tok in raw_owners.split(",")
        if tok.strip()
    )
    return GitHubOAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        owner_logins=owner_logins,
        public_base_url=public_base_url,
    )


def public_oauth_providers() -> dict[str, dict[str, Any]]:
    """Non-secret OAuth provider discovery payload safe for unauthenticated responses."""
    from engine.api.hooks.google_oauth import GOOGLE_PROVIDER, load_google_oauth_config

    gh_cfg = load_github_oauth_config()
    g_cfg = load_google_oauth_config()
    return {
        GOOGLE_PROVIDER: {
            "enabled": g_cfg.enabled,
            "label": "Continue with Google",
            "start_url": "/api/auth/google/start",
            "callback_path": "/api/auth/google/callback",
        },
        GITHUB_PROVIDER: {
            "enabled": gh_cfg.enabled,
            "label": "Continue with GitHub",
            "start_url": "/api/auth/github/start",
            "callback_path": "/api/auth/github/callback",
        },
    }


def safe_next_path(raw: str | None, *, default: str = "/symonchat/") -> str:
    """Validate an internal relative redirect path; reject open redirects."""
    candidate = (raw or "").strip()
    if not candidate:
        return default
    if not candidate.startswith("/") or candidate.startswith("//") or "\\" in candidate:
        return default
    if any(ch in candidate for ch in ("\r", "\n", "\x00")):
        return default
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme or parsed.netloc:
        return default
    return candidate


def safe_mobile_redirect_uri(raw: str | None) -> str:
    """Allow only explicitly whitelisted first-party Apple app OAuth callback URIs."""
    candidate = (raw or "").strip()
    if not candidate:
        return ""
    if candidate not in ALLOWED_MOBILE_REDIRECT_URIS:
        raise OAuthError("Unsupported mobile_redirect URI.")
    return candidate


def resolve_redirect_uri(cfg: GitHubOAuthConfig, *, scheme: str, host: str) -> str:
    if cfg.redirect_uri:
        return cfg.redirect_uri
    if cfg.public_base_url:
        return f"{cfg.public_base_url}/api/auth/github/callback"
    clean_host = (host or "127.0.0.1:8000").strip()
    clean_scheme = "https" if (scheme or "").lower() == "https" else "http"
    return f"{clean_scheme}://{clean_host}/api/auth/github/callback"


def build_github_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str = "",
) -> str:
    params: dict[str, str] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": GITHUB_SCOPE,
        "state": state,
        "allow_signup": "true",
    }
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"
    return f"{GITHUB_AUTHORIZE_URL}?{urllib.parse.urlencode(params)}"


def exchange_github_manifest_code(code: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Convert a temporary GitHub App Manifest code into client_id, client_secret, and owner info."""
    clean_code = (code or "").strip()
    if not clean_code or not all(ch.isalnum() or ch in ("-", "_") for ch in clean_code):
        raise OAuthError("Invalid GitHub App manifest code.")
    url = GITHUB_MANIFEST_CONVERSION_URL.format(code=urllib.parse.quote(clean_code, safe=""))
    req = urllib.request.Request(
        url,
        data=b"{}",
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise OAuthError(f"GitHub App manifest conversion failed (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OAuthError("Unable to reach GitHub to complete App registration.") from exc
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OAuthError("GitHub returned an invalid App manifest response.") from exc
    if not isinstance(parsed, dict):
        raise OAuthError("GitHub returned an unexpected App manifest payload.")
    client_id = str(parsed.get("client_id") or "").strip()
    client_secret = str(parsed.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise OAuthError("GitHub App response did not include client_id and client_secret.")
    owner_obj = parsed.get("owner") if isinstance(parsed.get("owner"), dict) else {}
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "owner_login": str(owner_obj.get("login") or "").strip(),
        "app_name": str(parsed.get("name") or "SyMoNeuRaL").strip(),
        "html_url": str(parsed.get("html_url") or "").strip(),
    }


def exchange_github_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    code_verifier: str = "",
    timeout: float = 15.0,
) -> str:
    """Exchange a GitHub OAuth authorization code for a short-lived bearer access token."""
    form: dict[str, str] = {
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
    }
    if code_verifier:
        form["code_verifier"] = code_verifier
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        GITHUB_TOKEN_URL,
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
    except (urllib.error.URLError, OSError) as exc:
        raise OAuthError(f"GitHub token exchange failed: {exc}") from exc
    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise OAuthError("GitHub token endpoint returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise OAuthError("GitHub token endpoint returned unexpected payload.")
    if payload.get("error"):
        desc = str(payload.get("error_description") or payload.get("error")).strip()
        raise OAuthError(f"GitHub rejected authorization: {desc}")
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise OAuthError("GitHub did not return an access token.")
    return token


def _github_api_get(url: str, access_token: str, *, timeout: float = 15.0) -> Any:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {access_token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as exc:
        raise OAuthError(f"GitHub API request failed: {exc}") from exc
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise OAuthError("GitHub API returned invalid JSON.") from exc


def fetch_github_identity(access_token: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Fetch immutable numeric GitHub user ID, login, and verified email list."""
    profile = _github_api_get(GITHUB_USER_URL, access_token, timeout=timeout)
    if not isinstance(profile, dict) or not profile.get("id"):
        raise OAuthError("GitHub user profile missing numeric id.")
    provider_user_id = str(profile["id"]).strip()
    provider_login = str(profile.get("login") or "").strip()

    raw_emails = _github_api_get(GITHUB_EMAILS_URL, access_token, timeout=timeout)
    verified: list[tuple[int, str]] = []
    if isinstance(raw_emails, list):
        for entry in raw_emails:
            if not isinstance(entry, dict) or entry.get("verified") is not True:
                continue
            raw_addr = str(entry.get("email") or "").strip()
            if not raw_addr:
                continue
            try:
                norm = normalize_email(raw_addr)
            except ValueError:
                continue
            priority = 0 if entry.get("primary") is True else 1
            verified.append((priority, norm))
    verified.sort(key=lambda item: item[0])

    deduped: list[str] = []
    seen: set[str] = set()
    for _, addr in verified:
        if addr not in seen:
            seen.add(addr)
            deduped.append(addr)

    return {
        "provider_user_id": provider_user_id,
        "login": provider_login,
        "name": str(profile.get("name") or provider_login or "").strip(),
        "verified_emails": deduped,
    }


# --- SQLite-backed OAuth State, Account Resolution, and Native Exchange Codes ----------------

def create_oauth_state(
    auth_hook: Any,
    *,
    provider: str,
    next_path: str,
    nonce: str,
    link_user_id: int | None = None,
    mobile_redirect_uri: str = "",
    code_verifier: str = "",
) -> str:
    """Create and persist a single-use 10-minute OAuth CSRF state + PKCE verifier (state SHA-256 hashed)."""
    raw_state = secrets.token_urlsafe(32)
    state_hash = sha256_hex(raw_state)
    nonce_hash = sha256_hex(nonce)
    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()
    expires_at = now + OAUTH_STATE_TTL_SECONDS
    with auth_hook._tx() as conn:
        conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now,))
        conn.execute(
            """
            INSERT INTO oauth_states (
                state_hash, provider, next_path, link_user_id, nonce_hash,
                mobile_redirect_uri, code_verifier, created_utc, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                state_hash,
                provider,
                next_path,
                int(link_user_id) if link_user_id is not None else None,
                nonce_hash,
                mobile_redirect_uri,
                str(code_verifier or ""),
                now_iso,
                expires_at,
            ),
        )
    return raw_state


def consume_oauth_state(
    auth_hook: Any,
    *,
    raw_state: str,
    provider: str,
    nonce: str | None,
) -> dict[str, Any]:
    """Atomically verify and consume a single-use OAuth state + companion nonce cookie."""
    if not raw_state or not nonce:
        raise OAuthError("Missing OAuth state or security cookie. Start sign-in again.")
    state_hash = sha256_hex(raw_state.strip())
    nonce_hash = sha256_hex(nonce.strip())
    now = time.time()
    with auth_hook._tx_immediate() as conn:
        row = conn.execute(
            """
            SELECT state_hash, provider, next_path, link_user_id, nonce_hash,
                   mobile_redirect_uri, code_verifier, expires_at
            FROM oauth_states
            WHERE state_hash = ?
            """,
            (state_hash,),
        ).fetchone()
        if not row:
            raise OAuthError("Invalid or already-used OAuth state. Start sign-in again.")
        conn.execute("DELETE FROM oauth_states WHERE state_hash = ?", (state_hash,))
        if row["provider"] != provider:
            raise OAuthError("OAuth provider mismatch.")
        if float(row["expires_at"]) < now:
            raise OAuthError("Sign-in session expired. Start sign-in again.")
        if not hmac.compare_digest(str(row["nonce_hash"]), nonce_hash):
            raise OAuthError("OAuth security check failed. Start sign-in again.")
        return {
            "provider": row["provider"],
            "next_path": row["next_path"],
            "link_user_id": row["link_user_id"],
            "mobile_redirect_uri": row["mobile_redirect_uri"] or "",
            "code_verifier": row["code_verifier"] or "",
        }


def resolve_or_provision_oauth_user(
    auth_hook: Any,
    *,
    provider: str,
    provider_user_id: str,
    provider_login: str,
    verified_emails: list[str],
    owner_logins: frozenset[str] = frozenset(),
    owner_emails: frozenset[str] = frozenset(),
    link_user_id: int | None = None,
    user_agent: str = "",
    ip_addr: str = "",
) -> tuple[str, dict[str, Any], bool]:
    """Resolve an authenticated GitHub identity to a SymonStack user and mint a 7-day session.

    Returns `(raw_session_token, formatted_user, newly_created)`.
    """
    clean_pid = str(provider_user_id or "").strip()
    clean_login = str(provider_login or "").strip()
    if not clean_pid:
        raise OAuthError("OAuth provider user ID is required.")
    primary_email = verified_emails[0] if verified_emails else ""
    now_iso = datetime.now(timezone.utc).isoformat()

    with auth_hook._tx_immediate() as conn:
        existing_link = conn.execute(
            """
            SELECT oi.id, oi.user_id, u.active
            FROM oauth_identities oi
            JOIN users u ON u.id = oi.user_id
            WHERE oi.provider = ? AND oi.provider_user_id = ?
            """,
            (provider, clean_pid),
        ).fetchone()

        # 1. Explicit link to an already signed-in user
        if link_user_id is not None:
            target = conn.execute("SELECT * FROM users WHERE id = ?", (int(link_user_id),)).fetchone()
            if not target or not target["active"]:
                raise OAuthError("Target account is disabled or missing.")
            if existing_link and int(existing_link["user_id"]) != int(target["id"]):
                raise OAuthError("This GitHub account is already linked to a different SyMoNeuRaL account.")
            _upsert_oauth_identity(
                conn,
                provider=provider,
                provider_user_id=clean_pid,
                provider_login=clean_login,
                provider_email=primary_email,
                user_id=int(target["id"]),
                now_iso=now_iso,
            )
            raw_token, user = auth_hook._insert_session_in_tx(
                conn, target, user_agent=user_agent, ip_addr=ip_addr
            )
            return raw_token, user, False

        # 2. Returning user already linked by immutable provider_user_id
        if existing_link is not None:
            if not existing_link["active"]:
                raise OAuthError("This SyMoNeuRaL account is disabled.")
            conn.execute(
                """
                UPDATE oauth_identities
                SET provider_login = ?, provider_email = ?, last_login_utc = ?
                WHERE id = ?
                """,
                (clean_login, primary_email, now_iso, existing_link["id"]),
            )
            user_row = conn.execute("SELECT * FROM users WHERE id = ?", (existing_link["user_id"],)).fetchone()
            raw_token, user = auth_hook._insert_session_in_tx(
                conn, user_row, user_agent=user_agent, ip_addr=ip_addr
            )
            return raw_token, user, False

        # 3. Explicit owner login / verified-email allowlist
        matched_user = None
        is_allowlisted_owner = bool(
            (clean_login and clean_login.lower() in owner_logins)
            or (owner_emails and any(em.lower() in owner_emails for em in verified_emails))
        )
        if is_allowlisted_owner:
            matched_user = conn.execute(
                "SELECT * FROM users WHERE role = 'owner' AND active = 1 ORDER BY id ASC LIMIT 1"
            ).fetchone()

        # 4. Verified-email match against existing active accounts (owner > admin > primary email)
        if matched_user is None and verified_emails:
            placeholders = ",".join("?" for _ in verified_emails)
            rows = conn.execute(
                f"SELECT * FROM users WHERE email IN ({placeholders}) AND active = 1",
                tuple(verified_emails),
            ).fetchall()
            if rows:
                email_rank = {addr: idx for idx, addr in enumerate(verified_emails)}
                rows.sort(
                    key=lambda r: (
                        _ROLE_PRIORITY.get(str(r["role"]), 99),
                        email_rank.get(str(r["email"]), 99),
                        int(r["id"]),
                    )
                )
                matched_user = rows[0]

        if matched_user is not None:
            _upsert_oauth_identity(
                conn,
                provider=provider,
                provider_user_id=clean_pid,
                provider_login=clean_login,
                provider_email=primary_email,
                user_id=int(matched_user["id"]),
                now_iso=now_iso,
            )
            raw_token, user = auth_hook._insert_session_in_tx(
                conn, matched_user, user_agent=user_agent, ip_addr=ip_addr
            )
            return raw_token, user, False

        # 5. Auto-provision a new customer account using GitHub's primary verified email
        if not primary_email:
            raise OAuthError(
                "Your GitHub account has no verified email address. Verify an email on GitHub and try again."
            )
        # Refuse if an inactive account already owns that email
        disabled = conn.execute("SELECT id, active FROM users WHERE email = ?", (primary_email,)).fetchone()
        if disabled is not None and not disabled["active"]:
            raise OAuthError("This SyMoNeuRaL account is disabled.")

        cur = conn.execute(
            """
            INSERT INTO users (email, role, active, password_hash, created_utc, password_updated_utc)
            VALUES (?, 'customer', 1, NULL, ?, NULL)
            """,
            (primary_email, now_iso),
        )
        uid = int(cur.lastrowid)
        chat_route = conn.execute("SELECT id FROM routes WHERE slug = '/symonchat'").fetchone()
        if chat_route:
            conn.execute(
                "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                (uid, chat_route["id"]),
            )
        _upsert_oauth_identity(
            conn,
            provider=provider,
            provider_user_id=clean_pid,
            provider_login=clean_login,
            provider_email=primary_email,
            user_id=uid,
            now_iso=now_iso,
        )
        new_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        raw_token, user = auth_hook._insert_session_in_tx(
            conn, new_row, user_agent=user_agent, ip_addr=ip_addr
        )
        return raw_token, user, True


def _upsert_oauth_identity(
    conn: Any,
    *,
    provider: str,
    provider_user_id: str,
    provider_login: str,
    provider_email: str,
    user_id: int,
    now_iso: str,
) -> None:
    conn.execute(
        """
        INSERT INTO oauth_identities (
            provider, provider_user_id, provider_login, provider_email,
            user_id, created_utc, last_login_utc
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(provider, provider_user_id) DO UPDATE SET
            provider_login = excluded.provider_login,
            provider_email = excluded.provider_email,
            last_login_utc = excluded.last_login_utc
        """,
        (provider, provider_user_id, provider_login, provider_email, user_id, now_iso, now_iso),
    )


def list_user_oauth_identities(auth_hook: Any, user_id: int) -> list[dict[str, Any]]:
    with auth_hook._tx() as conn:
        rows = conn.execute(
            """
            SELECT provider, provider_user_id, provider_login, provider_email, created_utc, last_login_utc
            FROM oauth_identities
            WHERE user_id = ?
            ORDER BY provider ASC
            """,
            (int(user_id),),
        ).fetchall()
        return [dict(r) for r in rows]


def unlink_user_oauth_identity(auth_hook: Any, user_id: int, provider: str) -> bool:
    clean_provider = (provider or "").strip().lower()
    with auth_hook._tx_immediate() as conn:
        user_row = conn.execute("SELECT id, password_hash FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not user_row:
            raise OAuthError("Account not found.")
        linked = conn.execute(
            "SELECT id, provider FROM oauth_identities WHERE user_id = ?",
            (int(user_id),),
        ).fetchall()
        matching = [r for r in linked if r["provider"] == clean_provider]
        if not matching:
            return False
        remaining_providers = len(linked) - len(matching)
        passkey_cnt = int(
            conn.execute(
                "SELECT COUNT(*) FROM user_passkeys WHERE user_id = ?",
                (int(user_id),),
            ).fetchone()[0]
        )
        if not user_row["password_hash"] and remaining_providers == 0 and passkey_cnt == 0:
            raise OAuthError("Add a Passkey, link another provider, or set an optional password before unlinking your only sign-in method.")
        conn.execute(
            "DELETE FROM oauth_identities WHERE user_id = ? AND provider = ?",
            (int(user_id), clean_provider),
        )
        return True


def create_oauth_exchange_code(auth_hook: Any, user_id: int) -> str:
    """Mint a single-use 120-second code for native iOS ASWebAuthenticationSession handoff."""
    raw_code = secrets.token_urlsafe(32)
    code_hash = sha256_hex(raw_code)
    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()
    with auth_hook._tx() as conn:
        conn.execute("DELETE FROM oauth_exchange_codes WHERE expires_at < ? OR used_utc IS NOT NULL", (now,))
        conn.execute(
            """
            INSERT INTO oauth_exchange_codes (code_hash, user_id, created_utc, expires_at, used_utc)
            VALUES (?, ?, ?, ?, NULL)
            """,
            (code_hash, int(user_id), now_iso, now + OAUTH_EXCHANGE_TTL_SECONDS),
        )
    return raw_code


def consume_oauth_exchange_code(
    auth_hook: Any,
    raw_code: str,
    *,
    user_agent: str = "",
    ip_addr: str = "",
) -> tuple[str, dict[str, Any]]:
    """Atomically exchange a single-use native OAuth code for a real 7-day session cookie."""
    clean = (raw_code or "").strip()
    if len(clean) < 16:
        raise OAuthError("Invalid OAuth exchange code.")
    code_hash = sha256_hex(clean)
    now = time.time()
    now_iso = datetime.now(timezone.utc).isoformat()
    with auth_hook._tx_immediate() as conn:
        row = conn.execute(
            """
            SELECT code_hash, user_id, expires_at, used_utc
            FROM oauth_exchange_codes
            WHERE code_hash = ?
            """,
            (code_hash,),
        ).fetchone()
        if not row or row["used_utc"] is not None or float(row["expires_at"]) < now:
            raise OAuthError("Invalid or expired OAuth exchange code.")
        conn.execute(
            "UPDATE oauth_exchange_codes SET used_utc = ? WHERE code_hash = ?",
            (now_iso, code_hash),
        )
        user_row = conn.execute("SELECT * FROM users WHERE id = ?", (int(row["user_id"]),)).fetchone()
        if not user_row or not user_row["active"]:
            raise OAuthError("Account is disabled or missing.")
        return auth_hook._insert_session_in_tx(conn, user_row, user_agent=user_agent, ip_addr=ip_addr)
