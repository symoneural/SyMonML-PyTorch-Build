"""
engine/api/hooks/auth_hook.py — Native SQLite + scrypt Auth & Route Access Control
===================================================================================
Zero external dependencies (pure Python stdlib hashlib.scrypt, hmac, secrets, sqlite3).

Security guarantees:
  - Passwords hashed with scrypt (n=16384, r=8, p=1) + random 16-byte salt
  - Session tokens & one-time setup invites stored ONLY as SHA-256 digests in SQLite
  - Initial seeded accounts (gmcdonald@symoneural.com, symonsayadmin@symoneural.com)
    have NO default password and CANNOT log in until set via local CLI or invite token
  - Per-route access control registry for https://symoneural.com/<slug>
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
AUTH_DB_PATH = Path(os.environ.get("SYMON_AUTH_DB", str(API_DATA_DIR / "symon_auth.sqlite3")))

SESSION_COOKIE_NAME = "symon_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600
INVITE_TTL_SECONDS = 30 * 60
MIN_PASSWORD_LEN = 8

# -----------------------------------------------------------------------------
# Site-wide settings (persisted in the `settings` table with audit trail).
# -----------------------------------------------------------------------------
# Toggling SETTING_CUSTOMER_CHAT_ENABLED to "0" rejects all new customer-facing
# chat generation server-side (before inference, tool dispatch, or token debit)
# while leaving sign-in, history, administration, and training unaffected.
# The default is intentionally "1" (ON): changing this constant does NOT change
# any live installation's current value because set_setting(...) writes the
# chosen value and _init_db only seeds a missing row.
SETTING_CUSTOMER_CHAT_ENABLED = "customer_chat_enabled"
SETTING_DEFAULTS: dict[str, str] = {
    SETTING_CUSTOMER_CHAT_ENABLED: "1",
}
KNOWN_SETTING_KEYS = frozenset(SETTING_DEFAULTS.keys())

INITIAL_USERS = (
    ("gmcdonald@symoneural.com", "owner"),
    ("symonsayadmin@symoneural.com", "admin"),
)

INITIAL_ROUTES = (
    (
        "/administration",
        "Administration & Access",
        "http://127.0.0.1:8000/administration/",
        0,
        "Manage user credentials, Bearer tokens, customer billing, and per-route permissions.",
    ),
    (
        "/symontraining",
        "SymonTraining Web Control",
        "http://127.0.0.1:8000/symontraining/",
        0,
        "Owner/Admin only: curated tests, exports, MinIO syncs, and RTX 5070 Ti training presets.",
    ),
    (
        "/symonchat",
        "SymonChat",
        "http://127.0.0.1:8000/symonchat/",
        0,
        "Commercial chat with Symon (token-metered for customers, unlimited testing for owners/admins).",
    ),
    (
        "/portal",
        "SyMoNeuRaL Portal",
        "http://127.0.0.1:8000/portal/",
        0,
        "Owner/Admin full lab portal: Chat playground, Live Teaching, MCP Bridge, and sysadmin telemetry.",
    ),
)

ADMIN_ONLY_SLUGS = ("/administration", "/symontraining", "/portal", "/learn", "/minio", "/s3")


def is_admin_only_route(slug: str) -> bool:
    return any(slug == root or slug.startswith(root + "/") for root in ADMIN_ONLY_SLUGS)


class AccessChangedError(ValueError):
    """A reviewed change no longer matches the saved state."""


_EMAIL_RE = re.compile(
    r"^(?=.{3,254}$)(?=.{1,64}@)[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_SLUG_RE = re.compile(r"^/[a-z0-9][a-z0-9/_-]{0,63}$")


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LEN} characters long.")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(actual, expected)


def normalize_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError(f"Invalid email address: {email}")
    local, domain = cleaned.split("@", 1)
    if local.startswith(".") or local.endswith(".") or ".." in local or ".." in domain:
        raise ValueError(f"Invalid email address: {email}")
    tld = domain.rsplit(".", 1)[-1]
    if len(tld) < 2 or not tld.isalpha():
        raise ValueError(f"Invalid email address: {email}")
    return cleaned


def normalize_route_slug(slug: str) -> str:
    cleaned = slug.strip().lower()
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    cleaned = cleaned.rstrip("/") or "/"
    if cleaned != "/" and not _SLUG_RE.match(cleaned):
        raise ValueError(f"Invalid route path '{slug}' (use lowercase letters, digits, -, _, /).")
    return cleaned


class AuthAccessHook:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or AUTH_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def _tx(self):
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    role TEXT NOT NULL DEFAULT 'member',
                    active INTEGER NOT NULL DEFAULT 1,
                    password_hash TEXT,
                    created_utc TEXT NOT NULL,
                    password_updated_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_hash TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_utc TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    user_agent TEXT DEFAULT '',
                    ip_addr TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS invite_tokens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_hash TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_utc TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    used_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS routes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    target_url TEXT NOT NULL DEFAULT '',
                    is_public INTEGER NOT NULL DEFAULT 0,
                    description TEXT NOT NULL DEFAULT '',
                    created_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_route_access (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    route_id INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
                    PRIMARY KEY (user_id, route_id)
                );

                CREATE TABLE IF NOT EXISTS api_tokens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    label TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'symontraining',
                    token_prefix TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    created_utc TEXT NOT NULL,
                    last_used_utc TEXT,
                    revoked_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_utc TEXT NOT NULL,
                    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    updated_by_email TEXT
                );

                CREATE TABLE IF NOT EXISTS settings_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT NOT NULL,
                    old_value TEXT,
                    new_value TEXT NOT NULL,
                    changed_utc TEXT NOT NULL,
                    changed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    changed_by_email TEXT,
                    note TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_settings_audit_key_time
                    ON settings_audit(key, changed_utc DESC);

                CREATE TABLE IF NOT EXISTS model_activations (
                    model_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    updated_utc TEXT NOT NULL,
                    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    updated_by_email TEXT,
                    note TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS model_activation_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model_id TEXT NOT NULL,
                    old_enabled INTEGER,
                    new_enabled INTEGER NOT NULL,
                    changed_utc TEXT NOT NULL,
                    changed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    changed_by_email TEXT,
                    note TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_model_activation_audit_id_time
                    ON model_activation_audit(model_id, changed_utc DESC);

                CREATE INDEX IF NOT EXISTS idx_sessions_user_id
                    ON sessions(user_id);

                CREATE INDEX IF NOT EXISTS idx_sessions_expires_at
                    ON sessions(expires_at);
                """
            )

            # Seed only the active flagship model as enabled on a fresh DB;
            # never overwrite an operator's existing toggle across restarts.
            conn.execute(
                "INSERT OR IGNORE INTO model_activations (model_id, enabled, updated_utc, updated_by_user_id, updated_by_email, note) "
                "VALUES ('symon-27b', 1, ?, NULL, 'seed:default', 'Active Symon 27B flagship seeded enabled')",
                (now,),
            )

            # Seed defaults ONLY for missing keys: never overwrite an operator's
            # existing production value just because the module was re-loaded.
            for skey, sdefault in SETTING_DEFAULTS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value, updated_utc, updated_by_user_id, updated_by_email) "
                    "VALUES (?, ?, ?, NULL, 'seed:default')",
                    (skey, sdefault, now),
                )

            # Seed initial allowlisted owner/admin accounts (NO default passwords!)
            for email, role in INITIAL_USERS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO users (email, role, active, password_hash, created_utc)
                    VALUES (?, ?, 1, NULL, ?)
                    """,
                    (email, role, now),
                )

            # Seed initial core stack routes
            for slug, name, target_url, is_public, desc in INITIAL_ROUTES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO routes (slug, name, target_url, is_public, description, created_utc)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (slug, name, target_url, is_public, desc, now),
                )

            # Grant initial seeded owner/admin accounts access to all seeded routes
            for email, _ in INITIAL_USERS:
                u = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
                if not u:
                    continue
                for r in conn.execute("SELECT id FROM routes").fetchall():
                    conn.execute(
                        "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                        (u["id"], r["id"]),
                    )

            conn.commit()

    # --- Password & Invite Management ---
    def set_password_for_email(self, email: str, password: str) -> dict[str, Any]:
        norm = normalize_email(email)
        pw_hash = hash_password(password)
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            row = conn.execute("SELECT id, email, role, active FROM users WHERE email = ?", (norm,)).fetchone()
            if not row:
                raise KeyError(f"User not found in allowlist: {norm}")
            conn.execute(
                "UPDATE users SET password_hash = ?, password_updated_utc = ? WHERE id = ?",
                (pw_hash, now, row["id"]),
            )
            conn.commit()
        return {"id": row["id"], "email": row["email"], "role": row["role"], "password_updated_utc": now}

    def create_invite_token(self, user_id_or_email: int | str, ttl_seconds: int = INVITE_TTL_SECONDS) -> dict[str, Any]:
        now_dt = datetime.now(timezone.utc)
        expires_at = time.time() + max(60, int(ttl_seconds))
        raw_token = secrets.token_urlsafe(24)
        tok_hash = _sha256_hex(raw_token)
        with self._tx() as conn:
            if isinstance(user_id_or_email, int):
                row = conn.execute("SELECT id, email, role FROM users WHERE id = ?", (user_id_or_email,)).fetchone()
            else:
                row = conn.execute(
                    "SELECT id, email, role FROM users WHERE email = ?",
                    (normalize_email(user_id_or_email),),
                ).fetchone()
            if not row:
                raise KeyError(f"User not found: {user_id_or_email}")
            conn.execute(
                """
                INSERT INTO invite_tokens (token_hash, user_id, created_utc, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (tok_hash, row["id"], now_dt.isoformat(), expires_at),
            )
            conn.commit()
        return {
            "user_id": row["id"],
            "email": row["email"],
            "token": raw_token,
            "expires_utc": datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat(),
            "setup_path": f"/administration/?setup={raw_token}",
        }

    def consume_invite_and_set_password(self, raw_token: str, new_password: str) -> dict[str, Any]:
        if not raw_token or len(raw_token.strip()) < 16:
            raise ValueError("Invalid setup token.")
        pw_hash = hash_password(new_password)
        tok_hash = _sha256_hex(raw_token.strip())
        now = time.time()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT it.id AS invite_id, it.user_id, it.expires_at, it.used_utc, u.email, u.role, u.active
                FROM invite_tokens it
                JOIN users u ON u.id = it.user_id
                WHERE it.token_hash = ?
                """,
                (tok_hash,),
            ).fetchone()
            if not row:
                raise ValueError("Invalid or unknown setup token.")
            if row["used_utc"] is not None:
                raise ValueError("This setup token has already been used.")
            if row["expires_at"] < now:
                raise ValueError("This setup token has expired. Generate a new invite.")
            if not row["active"]:
                raise ValueError("This account is disabled.")

            conn.execute(
                "UPDATE users SET password_hash = ?, password_updated_utc = ? WHERE id = ?",
                (pw_hash, now_iso, row["user_id"]),
            )
            conn.execute(
                "UPDATE invite_tokens SET used_utc = ? WHERE id = ?",
                (now_iso, row["invite_id"]),
            )
            conn.commit()
            return {"user_id": row["user_id"], "email": row["email"], "role": row["role"]}

    # --- Login & Session Lifecycle ---
    def authenticate_and_create_session(
        self,
        email: str,
        password: str,
        *,
        user_agent: str = "",
        ip_addr: str = "",
    ) -> tuple[str, dict[str, Any]]:
        norm = normalize_email(email)
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (norm,)).fetchone()
            if not row or not row["active"]:
                raise PermissionError("Invalid email or password.")
            if not row["password_hash"]:
                raise PermissionError(
                    "Password has not been set for this account yet. Run `bash engine/api/set_password.sh` on the host or use a one-time setup link."
                )
            if not verify_password(password, row["password_hash"]):
                raise PermissionError("Invalid email or password.")

            raw_token = secrets.token_urlsafe(32)
            tok_hash = _sha256_hex(raw_token)
            now_iso = datetime.now(timezone.utc).isoformat()
            expires_at = time.time() + SESSION_TTL_SECONDS
            conn.execute(
                """
                INSERT INTO sessions (token_hash, user_id, created_utc, expires_at, user_agent, ip_addr)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tok_hash, row["id"], now_iso, expires_at, user_agent[:200], ip_addr[:64]),
            )
            conn.commit()
            user = self._format_user(conn, row)
            return raw_token, user

    def get_session_user(self, raw_token: str | None) -> dict[str, Any] | None:
        if not raw_token:
            return None
        tok_hash = _sha256_hex(raw_token.strip())
        now = time.time()
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT s.id AS session_id, s.expires_at, u.*
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (tok_hash,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] < now or not row["active"]:
                conn.execute("DELETE FROM sessions WHERE id = ?", (row["session_id"],))
                conn.commit()
                return None
            user = self._format_user(conn, row)
            user["session_id"] = row["session_id"]
            return user

    def revoke_session_token(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        tok_hash = _sha256_hex(raw_token.strip())
        with self._tx() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (tok_hash,))
            conn.commit()

    def revoke_session_by_id(self, session_id: int) -> bool:
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0

    def change_own_password(self, user_id: int, current_password: str, new_password: str) -> None:
        with self._tx() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                raise PermissionError("Current password is incorrect.")
            new_hash = hash_password(new_password)
            now_iso = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE users SET password_hash = ?, password_updated_utc = ? WHERE id = ?",
                (new_hash, now_iso, user_id),
            )
            conn.commit()

    # --- Customer Self-Signup & Scoped Bearer Tokens ---
    def register_customer(
        self,
        email: str,
        password: str,
        *,
        user_agent: str = "",
        ip_addr: str = "",
    ) -> tuple[str, dict[str, Any]]:
        """Public commercial account creation: role='customer', access strictly limited to /symonchat."""
        norm = normalize_email(email)
        pw_hash = hash_password(password)
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO users (email, role, active, password_hash, created_utc, password_updated_utc)
                    VALUES (?, 'customer', 1, ?, ?, ?)
                    """,
                    (norm, pw_hash, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("An account with that email already exists. Please sign in instead.") from exc
            uid = cur.lastrowid
            chat_route = conn.execute("SELECT id FROM routes WHERE slug = '/symonchat'").fetchone()
            if chat_route:
                conn.execute(
                    "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                    (uid, chat_route["id"]),
                )
            raw_token = secrets.token_urlsafe(32)
            tok_hash = _sha256_hex(raw_token)
            expires_at = time.time() + SESSION_TTL_SECONDS
            conn.execute(
                """
                INSERT INTO sessions (token_hash, user_id, created_utc, expires_at, user_agent, ip_addr)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (tok_hash, uid, now, expires_at, user_agent[:200], ip_addr[:64]),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return raw_token, self._format_user(conn, row)

    def create_api_token(self, user_id: int, label: str, scope: str = "symontraining") -> dict[str, Any]:
        """Mint a SHA-256 hashed Bearer token for an owner/admin account (returned plaintext once)."""
        if scope not in ("symontraining", "admin"):
            raise ValueError("Token scope must be 'symontraining' or 'admin'.")
        clean_label = (label or "symontraining-cli").strip()[:80]
        raw = f"symon_tr_{secrets.token_urlsafe(28)}"
        prefix = raw[:16]
        tok_hash = _sha256_hex(raw)
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            u = conn.execute("SELECT id, email, role, active FROM users WHERE id = ?", (user_id,)).fetchone()
            if not u:
                raise KeyError(f"User not found: {user_id}")
            if u["role"] not in ("owner", "admin"):
                raise ValueError("Bearer control tokens may only be assigned to owner/admin accounts.")
            cur = conn.execute(
                """
                INSERT INTO api_tokens (user_id, label, scope, token_prefix, token_hash, created_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, clean_label, scope, prefix, tok_hash, now),
            )
            conn.commit()
            return {
                "id": cur.lastrowid,
                "user_id": user_id,
                "email": u["email"],
                "label": clean_label,
                "scope": scope,
                "token_prefix": prefix,
                "token": raw,
                "created_utc": now,
            }

    def verify_api_token(self, raw_token: str | None, required_scope: str = "symontraining") -> dict[str, Any] | None:
        if not raw_token:
            return None
        tok_hash = _sha256_hex(raw_token.strip())
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT t.id AS token_id, t.label, t.scope, t.revoked_utc, u.*
                FROM api_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = ?
                """,
                (tok_hash,),
            ).fetchone()
            if not row or row["revoked_utc"] is not None or not row["active"]:
                return None
            if row["role"] not in ("owner", "admin"):
                return None
            if required_scope and row["scope"] not in (required_scope, "admin"):
                return None
            conn.execute("UPDATE api_tokens SET last_used_utc = ? WHERE id = ?", (now, row["token_id"]))
            conn.commit()
            user = self._format_user(conn, row)
            user["api_token_id"] = row["token_id"]
            user["api_token_scope"] = row["scope"]
            return user

    def list_api_tokens(self) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute(
                """
                SELECT t.id, t.user_id, u.email, u.role, t.label, t.scope,
                       t.token_prefix, t.created_utc, t.last_used_utc, t.revoked_utc
                FROM api_tokens t
                JOIN users u ON u.id = t.user_id
                ORDER BY t.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def revoke_api_token(self, token_id: int) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE api_tokens SET revoked_utc = ? WHERE id = ? AND revoked_utc IS NULL",
                (now, token_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def get_user_by_id(self, user_id: int) -> dict[str, Any] | None:
        """Return formatted user dict by ID, or None if missing."""
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
            if not row:
                return None
            return self._format_user(conn, row)

    # --- Customer Developer API Keys (scope = 'chat' ONLY; blocked from admin/training) ---
    def create_customer_api_token(self, user_id: int, label: str) -> dict[str, Any]:
        """Mint a user-owned Developer API key (`scope='chat'`) strictly isolated from admin/training routes."""
        clean_label = (label or "").strip()[:64] or "Symon API Key"
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            u = conn.execute("SELECT id, email, role, active FROM users WHERE id = ?", (int(user_id),)).fetchone()
            if not u or not u["active"]:
                raise ValueError("Active account required to create an API key.")
            active_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM api_tokens WHERE user_id = ? AND scope = 'chat' AND revoked_utc IS NULL",
                (int(user_id),),
            ).fetchone()["cnt"]
            if int(active_count) >= 10:
                raise ValueError("Maximum of 10 active API keys reached; revoke an unused key first.")
            raw = "symon_live_" + secrets.token_urlsafe(24)
            tok_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            prefix = raw[:18]
            cur = conn.execute(
                """
                INSERT INTO api_tokens (user_id, label, scope, token_prefix, token_hash, created_utc)
                VALUES (?, ?, 'chat', ?, ?, ?)
                """,
                (int(user_id), clean_label, prefix, tok_hash, now),
            )
            conn.commit()
            return {
                "id": int(cur.lastrowid),
                "user_id": int(u["id"]),
                "email": u["email"],
                "label": clean_label,
                "scope": "chat",
                "token_prefix": prefix,
                "created_utc": now,
                "token": raw,
            }

    def list_customer_api_tokens(self, user_id: int) -> list[dict[str, Any]]:
        """List customer API keys belonging to `user_id` without exposing hashes."""
        with self._tx() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, label, scope, token_prefix, created_utc, last_used_utc, revoked_utc
                FROM api_tokens
                WHERE user_id = ? AND scope = 'chat'
                ORDER BY id DESC
                """,
                (int(user_id),),
            ).fetchall()
            return [dict(r) for r in rows]

    def revoke_customer_api_token(self, user_id: int, token_id: int) -> bool:
        """Revoke a customer API key only if owned by `user_id`."""
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            cur = conn.execute(
                """
                UPDATE api_tokens
                SET revoked_utc = ?
                WHERE id = ? AND user_id = ? AND scope = 'chat' AND revoked_utc IS NULL
                """,
                (now, int(token_id), int(user_id)),
            )
            conn.commit()
            return cur.rowcount > 0

    def verify_customer_api_token(self, raw_token: str | None) -> dict[str, Any] | None:
        """Verify a customer Bearer API key (`scope='chat'`). Never valid for admin/symontraining."""
        if not raw_token:
            return None
        tok_hash = hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT t.id AS token_id, t.user_id, t.label, t.scope,
                       u.email, u.role, u.active
                FROM api_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = ?
                  AND t.scope = 'chat'
                  AND t.revoked_utc IS NULL
                  AND u.active = 1
                """,
                (tok_hash,),
            ).fetchone()
            if not row:
                return None
            conn.execute("UPDATE api_tokens SET last_used_utc = ? WHERE id = ?", (now, row["token_id"]))
            conn.commit()
            return {
                "token_id": int(row["token_id"]),
                "user_id": int(row["user_id"]),
                "id": int(row["user_id"]),
                "email": row["email"],
                "role": row["role"],
                "active": bool(row["active"]),
                "label": row["label"],
                "scope": row["scope"],
            }

    # --- Route Authorization ---
    def check_route_access(self, route_path: str, user: dict[str, Any] | None) -> dict[str, Any]:
        slug = normalize_route_slug(route_path)
        # Hard server-side lock: owner/admin routes NEVER allow customers or non-admins
        if is_admin_only_route(slug):
            if user is None:
                return {"allowed": False, "status": 401, "reason": "login_required", "route": slug}
            if user["role"] not in ("owner", "admin"):
                return {"allowed": False, "status": 403, "reason": "admin_only_route", "route": slug}
            return {"allowed": True, "reason": "admin_role", "route": slug}

        # Match exact route or longest matching prefix in the routes table
        with self._tx() as conn:
            routes = conn.execute("SELECT * FROM routes ORDER BY LENGTH(slug) DESC").fetchall()
            matched = None
            for r in routes:
                rs = r["slug"]
                if slug == rs or slug.startswith(rs + "/"):
                    matched = r
                    break

            if matched and matched["is_public"]:
                return {"allowed": True, "reason": "public_route", "route": matched["slug"]}

            if user is None:
                return {"allowed": False, "status": 401, "reason": "login_required", "route": matched["slug"] if matched else slug}

            if user["role"] in ("owner", "admin"):
                return {"allowed": True, "reason": "admin_role", "route": matched["slug"] if matched else slug}

            if not matched:
                return {"allowed": False, "status": 403, "reason": "route_not_granted", "route": slug}

            grant = conn.execute(
                "SELECT 1 FROM user_route_access WHERE user_id = ? AND route_id = ?",
                (user["id"], matched["id"]),
            ).fetchone()
            if grant:
                return {"allowed": True, "reason": "explicit_grant", "route": matched["slug"]}
            return {"allowed": False, "status": 403, "reason": "access_denied", "route": matched["slug"]}

    # --- Admin CRUD (Users, Routes, Access Matrix, Sessions) ---
    def _format_user(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        grants = conn.execute(
            """
            SELECT r.slug, r.name, r.target_url, r.is_public
            FROM routes r
            LEFT JOIN user_route_access ura ON ura.route_id = r.id AND ura.user_id = ?
            WHERE r.is_public = 1 OR ura.user_id IS NOT NULL OR ? IN ('owner', 'admin')
            ORDER BY r.id ASC
            """,
            (row["id"], row["role"]),
        ).fetchall()
        explicit_ids = [
            int(r["route_id"])
            for r in conn.execute(
                "SELECT route_id FROM user_route_access WHERE user_id = ?", (row["id"],)
            ).fetchall()
        ]
        return {
            "id": row["id"],
            "email": row["email"],
            "role": row["role"],
            "active": bool(row["active"]),
            "has_password": bool(row["password_hash"]),
            "created_utc": row["created_utc"],
            "password_updated_utc": row["password_updated_utc"],
            "route_ids": explicit_ids,
            "accessible_routes": [
                dict(g) for g in grants
                if row["role"] in ("owner", "admin") or not is_admin_only_route(g["slug"])
            ],
        }

    def list_users(self) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
            return [self._format_user(conn, r) for r in rows]

    def create_user(self, email: str, role: str = "customer", password: str | None = None) -> dict[str, Any]:
        norm = normalize_email(email)
        if role not in ("owner", "admin", "member", "customer"):
            raise ValueError("Role must be one of: owner, admin, member, customer.")
        pw_hash = hash_password(password) if password else None
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO users (email, role, active, password_hash, created_utc, password_updated_utc)
                    VALUES (?, ?, 1, ?, ?, ?)
                    """,
                    (norm, role, pw_hash, now, now if pw_hash else None),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"User already exists: {norm}") from exc
            uid = cur.lastrowid
            if role in ("owner", "admin"):
                for r in conn.execute("SELECT id FROM routes").fetchall():
                    conn.execute(
                        "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                        (uid, r["id"]),
                    )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return self._format_user(conn, row)

    def update_user(self, user_id: int, *, role: str | None = None, active: bool | None = None) -> dict[str, Any]:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError(f"User not found: {user_id}")
            new_role = role if role is not None else row["role"]
            if new_role not in ("owner", "admin", "member", "customer"):
                raise ValueError("Role must be owner, admin, member, or customer.")
            new_active = int(active) if active is not None else row["active"]
            conn.execute("UPDATE users SET role = ?, active = ? WHERE id = ?", (new_role, new_active, user_id))
            if new_role in ("owner", "admin"):
                for r in conn.execute("SELECT id FROM routes").fetchall():
                    conn.execute(
                        "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                        (user_id, r["id"]),
                    )
            if not new_active:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.commit()
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._format_user(conn, updated)

    def list_routes(self) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM routes ORDER BY id ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["is_public"] = bool(d["is_public"])
                d["admin_only"] = is_admin_only_route(d["slug"])
                out.append(d)
            return out

    def create_route(
        self,
        *,
        slug: str,
        name: str,
        target_url: str = "",
        is_public: bool = False,
        description: str = "",
    ) -> dict[str, Any]:
        norm = normalize_route_slug(slug)
        if is_public and is_admin_only_route(norm):
            raise ValueError("Administrator-only routes cannot be made public.")
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO routes (slug, name, target_url, is_public, description, created_utc)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (norm, name.strip() or norm, target_url.strip(), int(is_public), description.strip(), now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"Route already exists: {norm}") from exc
            rid = cur.lastrowid
            # Auto-grant owners & admins access to newly created routes
            for u in conn.execute("SELECT id FROM users WHERE role IN ('owner', 'admin')").fetchall():
                conn.execute(
                    "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                    (u["id"], rid),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM routes WHERE id = ?", (rid,)).fetchone()
            d = dict(row)
            d["is_public"] = bool(d["is_public"])
            return d

    def update_route(
        self,
        route_id: int,
        *,
        name: str | None = None,
        target_url: str | None = None,
        is_public: bool | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
            if not row:
                raise KeyError(f"Route not found: {route_id}")
            if is_public is True and is_admin_only_route(row["slug"]):
                raise ValueError("Administrator-only routes cannot be made public.")
            conn.execute(
                """
                UPDATE routes
                SET name = ?, target_url = ?, is_public = ?, description = ?
                WHERE id = ?
                """,
                (
                    name.strip() if name is not None else row["name"],
                    target_url.strip() if target_url is not None else row["target_url"],
                    int(is_public) if is_public is not None else row["is_public"],
                    description.strip() if description is not None else row["description"],
                    route_id,
                ),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM routes WHERE id = ?", (route_id,)).fetchone()
            d = dict(updated)
            d["is_public"] = bool(d["is_public"])
            return d

    def delete_route(self, route_id: int) -> bool:
        with self._tx() as conn:
            row = conn.execute("SELECT slug FROM routes WHERE id = ?", (route_id,)).fetchone()
            if not row:
                raise KeyError(f"Route not found: {route_id}")
            if row["slug"] in ADMIN_ONLY_SLUGS or row["slug"] == "/symonchat":
                raise ValueError("Built-in routes cannot be removed from the registry.")
            cur = conn.execute("DELETE FROM routes WHERE id = ?", (route_id,))
            conn.commit()
            return cur.rowcount > 0

    def get_user_access(self, user_id: int) -> dict[str, Any]:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise KeyError(f"User not found: {user_id}")
            return self._format_user(conn, row)

    def apply_user_route_access(self, user_id: int, changes: list[dict[str, Any]]) -> dict[str, Any]:
        route_ids = [change["route_id"] for change in changes]
        if not route_ids or len(set(route_ids)) != len(route_ids) or len(route_ids) > 100:
            raise ValueError("Provide 1–100 distinct route changes.")
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if user is None:
                raise KeyError(f"User not found: {user_id}")
            if not user["active"] or user["role"] in ("owner", "admin"):
                raise ValueError("Route grants can only be edited for active non-admin accounts.")

            # Validate the entire review against current state before changing any row.
            for change in changes:
                rid = change["route_id"]
                route = conn.execute("SELECT * FROM routes WHERE id = ?", (rid,)).fetchone()
                if route is None:
                    raise KeyError(f"Route not found: {rid}")
                if is_admin_only_route(route["slug"]) or route["is_public"]:
                    raise ValueError(f"Access to {route['slug']} is set by its policy, not a user grant.")
                previous = conn.execute(
                    "SELECT 1 FROM user_route_access WHERE user_id = ? AND route_id = ?",
                    (user_id, rid),
                ).fetchone() is not None
                expected = change.get("expected_allowed")
                if expected is not None and previous != expected:
                    raise AccessChangedError("Access changed since review. Refresh before applying.")

            for change in changes:
                rid = change["route_id"]
                if change["allowed"]:
                    conn.execute(
                        "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                        (user_id, rid),
                    )
                else:
                    conn.execute(
                        "DELETE FROM user_route_access WHERE user_id = ? AND route_id = ?",
                        (user_id, rid),
                    )
            result = self._format_user(conn, user)
            conn.commit()
            return result

    def set_user_route_access(self, user_id: int, route_id: int, allowed: bool) -> dict[str, Any]:
        self.apply_user_route_access(user_id, [{"route_id": route_id, "allowed": allowed}])
        return {"user_id": user_id, "route_id": route_id, "allowed": allowed}

    def list_sessions(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._tx() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            conn.commit()
            rows = conn.execute(
                """
                SELECT s.id, s.user_id, u.email, u.role, s.created_utc, s.expires_at, s.ip_addr, s.user_agent
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                ORDER BY s.id DESC
                """
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["expires_utc"] = datetime.fromtimestamp(r["expires_at"], tz=timezone.utc).isoformat()
                out.append(d)
            return out

    # --- Site-wide Settings (persisted + audited) ---
    # Each setting lives in the `settings` table as a key/value string pair
    # (callers normalize booleans to "1"/"0"). Every change writes a row to
    # `settings_audit` recording the old value, new value, who changed it,
    # and when. The getters never write, so they are cheap to call on the
    # hot chat path. _init_db seeds any missing default key on first start
    # but never overwrites an existing value, so a deployment's live setting
    # is preserved across restarts and process reloads.
    _BOOL_TRUE = frozenset({"1", "true", "on", "yes"})
    _BOOL_FALSE = frozenset({"0", "false", "off", "no"})

    @classmethod
    def _coerce_bool_str(cls, value: Any) -> str:
        """Normalize a bool-ish input to the canonical '1' or '0' string."""
        if isinstance(value, bool):
            return "1" if value else "0"
        s = str(value).strip().lower()
        if s in cls._BOOL_TRUE:
            return "1"
        if s in cls._BOOL_FALSE:
            return "0"
        raise ValueError(f"Expected a boolean-ish value, got: {value!r}")

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Return the raw string value for `key`, or `default` if unset."""
        with self._tx() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row is None:
                if default is not None:
                    return default
                return SETTING_DEFAULTS.get(key)
            return row["value"]

    def get_bool_setting(self, key: str, default: bool = False) -> bool:
        """Return the setting coerced to a bool, falling back to `default`."""
        raw = self.get_setting(key, default=None)
        if raw is None:
            return default
        return raw.strip().lower() in self._BOOL_TRUE

    def list_settings(self) -> dict[str, dict[str, Any]]:
        """Return every known setting as a dict: `{key: {value, updated_utc, updated_by_email}}`."""
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT key, value, updated_utc, updated_by_email FROM settings ORDER BY key ASC"
            ).fetchall()
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                out[r["key"]] = {
                    "value": r["value"],
                    "updated_utc": r["updated_utc"],
                    "updated_by_email": r["updated_by_email"] or "",
                }
            # Make sure every known key is represented, even if it was deleted.
            for k, v in SETTING_DEFAULTS.items():
                out.setdefault(k, {"value": v, "updated_utc": "", "updated_by_email": "seed:default"})
            return out

    def set_setting(
        self,
        key: str,
        value: Any,
        *,
        actor_user_id: int | None,
        actor_email: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Persist `key=value` and record an audit row.

        - Returns `{key, old_value, new_value, updated_utc, updated_by_email, changed: bool}`.
        - If the new value equals the current value, no audit row is added and
          `changed` is False (idempotent no-op save).
        - Booleans are normalized to "1"/"0". Other values are stored as plain strings.
        - This method is admin-callable only by route in `app.py`; it does not
          itself enforce role, by design, so the auth tier stays testable.
        """
        if key not in KNOWN_SETTING_KEYS:
            raise KeyError(f"Unknown setting key: {key!r}")
        new_value = self._coerce_bool_str(value) if key in {SETTING_CUSTOMER_CHAT_ENABLED} else str(value)
        now = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            old_value = row["value"] if row is not None else None
            changed = old_value != new_value
            conn.execute(
                "INSERT INTO settings (key, value, updated_utc, updated_by_user_id, updated_by_email) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET "
                "value = excluded.value, updated_utc = excluded.updated_utc, "
                "updated_by_user_id = excluded.updated_by_user_id, "
                "updated_by_email = excluded.updated_by_email",
                (key, new_value, now, actor_user_id, actor_email or ""),
            )
            if changed:
                conn.execute(
                    "INSERT INTO settings_audit (key, old_value, new_value, changed_utc, "
                    "changed_by_user_id, changed_by_email, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, old_value, new_value, now, actor_user_id, actor_email or "", note[:280]),
                )
            conn.commit()
        return {
            "key": key,
            "old_value": old_value,
            "new_value": new_value,
            "updated_utc": now,
            "updated_by_email": actor_email or "",
            "changed": changed,
        }

    def list_settings_audit(self, key: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent audit rows, most-recent-first, optionally filtered by key."""
        limit = max(1, min(int(limit), 200))
        with self._tx() as conn:
            if key is None:
                rows = conn.execute(
                    "SELECT id, key, old_value, new_value, changed_utc, changed_by_email, note "
                    "FROM settings_audit ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, key, old_value, new_value, changed_utc, changed_by_email, note "
                    "FROM settings_audit WHERE key = ? ORDER BY id DESC LIMIT ?",
                    (key, limit),
                ).fetchall()
            return [dict(r) for r in rows]

    # ---------- Model commissioning activation toggles ----------
    def get_model_activations(self) -> dict[str, dict[str, Any]]:
        """Return persisted per-model activation flags `{model_id: {enabled, updated_utc, updated_by_email, note}}`."""
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT model_id, enabled, updated_utc, updated_by_email, note FROM model_activations ORDER BY model_id ASC"
            ).fetchall()
            return {
                r["model_id"]: {
                    "enabled": bool(r["enabled"]),
                    "updated_utc": r["updated_utc"],
                    "updated_by_email": r["updated_by_email"] or "",
                    "note": r["note"] or "",
                }
                for r in rows
            }

    def set_model_activation(
        self,
        model_id: str,
        enabled: bool,
        *,
        actor_user_id: int | None,
        actor_email: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Persist commissioning enable/disable toggle for `model_id` and record audit row."""
        mid = str(model_id or "").strip()
        if not mid:
            raise ValueError("model_id is required")
        new_int = 1 if enabled else 0
        now = datetime.now(timezone.utc).isoformat()
        clean_note = (note or "").strip()[:280]
        with self._tx() as conn:
            row = conn.execute("SELECT enabled FROM model_activations WHERE model_id = ?", (mid,)).fetchone()
            old_bool = bool(row["enabled"]) if row is not None else False
            old_int = int(row["enabled"]) if row is not None else None
            changed = old_int != new_int
            conn.execute(
                "INSERT INTO model_activations (model_id, enabled, updated_utc, updated_by_user_id, updated_by_email, note) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(model_id) DO UPDATE SET "
                "enabled = excluded.enabled, updated_utc = excluded.updated_utc, "
                "updated_by_user_id = excluded.updated_by_user_id, "
                "updated_by_email = excluded.updated_by_email, "
                "note = excluded.note",
                (mid, new_int, now, actor_user_id, actor_email or "", clean_note),
            )
            if changed:
                conn.execute(
                    "INSERT INTO model_activation_audit (model_id, old_enabled, new_enabled, changed_utc, "
                    "changed_by_user_id, changed_by_email, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (mid, old_int, new_int, now, actor_user_id, actor_email or "", clean_note),
                )
            conn.commit()
        return {
            "model_id": mid,
            "old_enabled": old_bool,
            "enabled": bool(new_int),
            "updated_utc": now,
            "updated_by_email": actor_email or "",
            "note": clean_note,
            "changed": changed,
        }

    def list_model_activation_audit(self, model_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        """Return recent model activation audit rows, newest first."""
        limit = max(1, min(int(limit), 200))
        with self._tx() as conn:
            if model_id is None:
                rows = conn.execute(
                    "SELECT id, model_id, old_enabled, new_enabled, changed_utc, changed_by_email, note "
                    "FROM model_activation_audit ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, model_id, old_enabled, new_enabled, changed_utc, changed_by_email, note "
                    "FROM model_activation_audit WHERE model_id = ? ORDER BY id DESC LIMIT ?",
                    (model_id, limit),
                ).fetchall()
            return [
                {
                    **dict(r),
                    "old_enabled": bool(r["old_enabled"]) if r["old_enabled"] is not None else None,
                    "new_enabled": bool(r["new_enabled"]),
                }
                for r in rows
            ]
