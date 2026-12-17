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

import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from engine.api.hooks.auth_crypto import (
    MIN_PASSWORD_LEN,
    hash_password,
    normalize_email,
    normalize_route_slug,
    sha256_hex as _sha256_hex,
    verify_password,
)
from engine.api.hooks.auth_schema import (
    ADMIN_ONLY_SLUGS,
    INITIAL_ROUTES,
    INITIAL_USERS,
    INVITE_TTL_SECONDS,
    KNOWN_SETTING_KEYS,
    MAGIC_LINK_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    SETTING_CUSTOMER_CHAT_ENABLED,
    SETTING_DEFAULTS,
    AccessChangedError,
    grant_admin_defaults,
    init_auth_db,
    is_account_app_route,
    is_admin_only_route,
)

API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
AUTH_DB_PATH = Path(os.environ.get("SYMON_AUTH_DB", str(API_DATA_DIR / "symon_auth.sqlite3")))



#: The actor for in-process callers (CLI scripts, tests): never derived from a web request.
SYSTEM_ACTOR: dict[str, Any] = {"id": 0, "role": "system", "email": "system"}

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

    @contextmanager
    def _tx_immediate(self):
        """Acquire a SQLite RESERVED write lock at transaction start so read-then-write invariants cannot race."""
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA synchronous = NORMAL")
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._tx() as conn:
            init_auth_db(conn)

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
            conn.execute("DELETE FROM invite_tokens WHERE expires_at < ? OR used_utc IS NOT NULL", (time.time(),))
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
                    "No password is stored for this account. Sign in with a Passkey, Google/GitHub, or use Forgot Password to set an optional password."
                )
            if not verify_password(password, row["password_hash"]):
                raise PermissionError("Invalid email or password.")

            return self._insert_session_in_tx(conn, row, user_agent=user_agent, ip_addr=ip_addr)

    def _insert_session_in_tx(
        self,
        conn: sqlite3.Connection,
        user_row: sqlite3.Row,
        *,
        user_agent: str = "",
        ip_addr: str = "",
    ) -> tuple[str, dict[str, Any]]:
        raw_token = secrets.token_urlsafe(32)
        tok_hash = _sha256_hex(raw_token)
        now_ts = time.time()
        now_iso = datetime.now(timezone.utc).isoformat()
        expires_at = now_ts + SESSION_TTL_SECONDS
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now_ts,))
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, created_utc, expires_at, user_agent, ip_addr)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (tok_hash, user_row["id"], now_iso, expires_at, user_agent[:200], ip_addr[:64]),
        )
        return raw_token, self._format_user(conn, user_row)

    def create_session_for_user(
        self,
        user_id: int,
        *,
        user_agent: str = "",
        ip_addr: str = "",
    ) -> tuple[str, dict[str, Any]]:
        """Mint a 7-day session cookie token for an already-verified active user (e.g. OAuth login)."""
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
            if not row or not row["active"]:
                raise PermissionError("Account is disabled or does not exist.")
            return self._insert_session_in_tx(conn, row, user_agent=user_agent, ip_addr=ip_addr)

    def get_active_user_by_email(self, email: str) -> dict[str, Any] | None:
        """Return safe summary for an active user matching `email`, or None."""
        try:
            norm = normalize_email(email)
        except ValueError:
            return None
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ? AND active = 1", (norm,)).fetchone()
            if not row:
                return None
            return self._format_user(conn, row)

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
            if not row:
                raise PermissionError("Account not found.")
            if row["password_hash"]:
                if not verify_password(current_password, row["password_hash"]):
                    raise PermissionError("Current password is incorrect.")
            new_hash = hash_password(new_password)
            now_iso = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE users SET password_hash = ?, password_updated_utc = ? WHERE id = ?",
                (new_hash, now_iso, user_id),
            )
            conn.commit()

    def remove_own_password(self, user_id: int, *, allow_email_fallback: bool = False) -> bool:
        """Erase the stored password hash (passwordless minimal storage) with a self-lockout guard."""
        with self._tx_immediate() as conn:
            row = conn.execute("SELECT id, password_hash FROM users WHERE id = ?", (int(user_id),)).fetchone()
            if not row:
                raise KeyError("Account not found.")
            if not row["password_hash"]:
                return False
            oauth_cnt = conn.execute(
                "SELECT COUNT(*) FROM oauth_identities WHERE user_id = ?",
                (int(user_id),),
            ).fetchone()[0]
            passkey_cnt = conn.execute(
                "SELECT COUNT(*) FROM user_passkeys WHERE user_id = ?",
                (int(user_id),),
            ).fetchone()[0]
            if oauth_cnt == 0 and passkey_cnt == 0 and not allow_email_fallback:
                raise ValueError(
                    "Add a Passkey or link Google/GitHub before removing your stored password so you never lock yourself out."
                )
            conn.execute(
                "UPDATE users SET password_hash = NULL, password_updated_utc = NULL WHERE id = ?",
                (int(user_id),),
            )
            return True

    def create_magic_login_token(
        self,
        email: str,
        *,
        next_path: str = "/symonchat/",
        allow_signup: bool = True,
        ttl_seconds: int = MAGIC_LINK_TTL_SECONDS,
    ) -> dict[str, Any]:
        """Mint a single-use 15-minute SHA-256 magic sign-in token (stores zero password)."""
        norm = normalize_email(email)
        now = time.time()
        now_iso = datetime.now(timezone.utc).isoformat()
        expires_at = now + max(60, int(ttl_seconds))
        raw_token = secrets.token_urlsafe(32)
        tok_hash = _sha256_hex(raw_token)
        clean_next = next_path if isinstance(next_path, str) and next_path.startswith("/") and not next_path.startswith("//") else "/symonchat/"
        with self._tx() as conn:
            conn.execute("DELETE FROM magic_login_tokens WHERE expires_at < ? OR used_utc IS NOT NULL", (now,))
            row = conn.execute("SELECT id, active FROM users WHERE email = ?", (norm,)).fetchone()
            user_id = int(row["id"]) if row is not None else None
            if row is not None and not row["active"]:
                raise PermissionError("This account is disabled.")
            if row is None and not allow_signup:
                raise KeyError(f"User not found: {norm}")
            conn.execute(
                """
                INSERT INTO magic_login_tokens (
                    token_hash, email, user_id, next_path, allow_signup, created_utc, expires_at, used_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (tok_hash, norm, user_id, clean_next, int(bool(allow_signup)), now_iso, expires_at),
            )
        return {
            "email": norm,
            "token": raw_token,
            "next_path": clean_next,
            "expires_utc": datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat(),
        }

    def consume_magic_login_token(
        self,
        raw_token: str,
        *,
        user_agent: str = "",
        ip_addr: str = "",
    ) -> tuple[str, dict[str, Any], str, bool]:
        """Atomically consume a single-use magic sign-in token and mint a 7-day session.

        Returns `(raw_session_token, formatted_user, next_path, newly_created)`.
        """
        clean = (raw_token or "").strip()
        if len(clean) < 16:
            raise ValueError("Invalid sign-in link.")
        tok_hash = _sha256_hex(clean)
        now = time.time()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._tx_immediate() as conn:
            row = conn.execute(
                "SELECT * FROM magic_login_tokens WHERE token_hash = ?",
                (tok_hash,),
            ).fetchone()
            if not row or row["used_utc"] is not None or float(row["expires_at"]) < now:
                raise ValueError("This sign-in link is invalid or has expired. Request a fresh link.")
            conn.execute(
                "UPDATE magic_login_tokens SET used_utc = ? WHERE token_hash = ?",
                (now_iso, tok_hash),
            )
            conn.execute("DELETE FROM magic_login_tokens WHERE expires_at < ?", (now,))

            created = False
            user_row = conn.execute("SELECT * FROM users WHERE email = ?", (row["email"],)).fetchone()
            if user_row is None:
                if not row["allow_signup"]:
                    raise ValueError("No active account matches this sign-in link.")
                cur = conn.execute(
                    """
                    INSERT INTO users (email, role, active, password_hash, created_utc, password_updated_utc)
                    VALUES (?, 'customer', 1, NULL, ?, NULL)
                    """,
                    (row["email"], now_iso),
                )
                uid = int(cur.lastrowid)
                chat_route = conn.execute("SELECT id FROM routes WHERE slug = '/symonchat'").fetchone()
                if chat_route:
                    conn.execute(
                        "INSERT OR IGNORE INTO user_route_access (user_id, route_id) VALUES (?, ?)",
                        (uid, chat_route["id"]),
                    )
                user_row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
                created = True
            elif not user_row["active"]:
                raise PermissionError("This account is disabled.")

            raw_session, formatted_user = self._insert_session_in_tx(
                conn, user_row, user_agent=user_agent, ip_addr=ip_addr
            )
            return raw_session, formatted_user, str(row["next_path"] or "/symonchat/"), created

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
            tok_hash = _sha256_hex(raw)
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
        tok_hash = _sha256_hex(raw_token.strip())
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
    def gateway_account(self, token: str | None, slug: str) -> tuple[bool, int | None]:
        """Validate each asset or action in one read, without building the account profile."""
        if not token or not is_account_app_route(slug):
            return False, None
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT a.user_id AS granted
                FROM sessions s JOIN users u ON u.id = s.user_id
                LEFT JOIN routes r ON r.slug = ? AND r.is_public = 0
                LEFT JOIN user_route_access a ON a.route_id = r.id AND a.user_id = s.user_id
                WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1
                """,
                (slug, _sha256_hex(token.strip()), time.time()),
            ).fetchone()
            return (True, row["granted"]) if row else (False, None)

    def account_app_grants(self, user_id: int, session_id: int) -> set[str]:
        """Read fresh, explicit, non-public grants for this exact active session."""
        with self._tx() as conn:
            rows = conn.execute(
                """
                SELECT r.slug
                FROM sessions s JOIN users u ON u.id = s.user_id
                JOIN user_route_access a ON a.user_id = u.id
                JOIN routes r ON r.id = a.route_id
                WHERE s.id = ? AND u.id = ? AND s.expires_at > ?
                  AND u.active = 1 AND r.is_public = 0
                """,
                (session_id, user_id, time.time()),
            )
            return {r["slug"] for r in rows if not is_admin_only_route(r["slug"])}

    def check_route_access(self, route_path: str, user: dict[str, Any] | None) -> dict[str, Any]:
        slug = normalize_route_slug(route_path)
        # Hard server-side lock: owner/admin routes NEVER allow customers or non-admins
        if is_admin_only_route(slug):
            if user is None:
                return {"allowed": False, "status": 401, "reason": "login_required", "route": slug}
            if user["role"] not in ("owner", "admin"):
                return {"allowed": False, "status": 403, "reason": "admin_only_route", "route": slug}
            return {"allowed": True, "reason": "admin_role", "route": slug}

        if is_account_app_route(slug):
            if not user or not user.get("session_id"):
                return {"allowed": False, "status": 401, "reason": "login_required", "route": slug}
            if slug in self.account_app_grants(user["id"], user["session_id"]):
                return {"allowed": True, "reason": "explicit_grant", "route": slug}
            return {"allowed": False, "status": 403, "reason": "access_denied", "route": slug}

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
            SELECT r.slug, r.name, r.target_url, r.is_public, ura.route_id AS explicit_id
            FROM routes r
            LEFT JOIN user_route_access ura ON ura.route_id = r.id AND ura.user_id = ?
            WHERE r.is_public = 1 OR ura.user_id IS NOT NULL OR ? IN ('owner', 'admin')
            ORDER BY r.id ASC
            """,
            (row["id"], row["role"]),
        ).fetchall()
        is_admin = row["role"] in ("owner", "admin")
        explicit_ids = [
            int(r["route_id"])
            for r in conn.execute(
                "SELECT route_id FROM user_route_access WHERE user_id = ?", (row["id"],)
            ).fetchall()
        ]
        oauth_providers = [
            str(r["provider"])
            for r in conn.execute(
                "SELECT DISTINCT provider FROM oauth_identities WHERE user_id = ? ORDER BY provider ASC",
                (row["id"],),
            ).fetchall()
        ]
        passkey_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM user_passkeys WHERE user_id = ?",
                (row["id"],),
            ).fetchone()[0]
        )
        return {
            "id": row["id"],
            "email": row["email"],
            "role": row["role"],
            "active": bool(row["active"]),
            "has_password": bool(row["password_hash"]),
            "oauth_providers": oauth_providers,
            "passkey_count": passkey_count,
            "created_utc": row["created_utc"],
            "password_updated_utc": row["password_updated_utc"],
            "route_ids": explicit_ids,
            "accessible_routes": [
                {k: g[k] for k in g.keys() if k != "explicit_id" and (k != "target_url" or is_admin)}
                for g in grants
                if (is_admin or not is_admin_only_route(g["slug"]))
                and (not is_account_app_route(g["slug"]) or (g["explicit_id"] and not g["is_public"]))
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
                grant_admin_defaults(conn, uid)
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return self._format_user(conn, row)

    # --- Owner-role guard ------------------------------------------------------------------------
    # Only an active owner may grant or remove the owner role, deactivate an owner, or issue an
    # owner's invite (an invite sets the account's password). The last active owner can never be
    # demoted or deactivated. The acting user's role is re-read inside the same transaction, never
    # trusted from a session dict. Requests always pass the signed-in user; in-process callers (CLI,
    # tests) pass SYSTEM_ACTOR explicitly, so a new route cannot skip the check by omission.

    @staticmethod
    def _actor_is_owner(conn: sqlite3.Connection, actor: dict[str, Any]) -> bool:
        if actor is SYSTEM_ACTOR:
            return True
        row = conn.execute("SELECT role, active FROM users WHERE id = ?", (int(actor.get("id") or 0),)).fetchone()
        return bool(row and row["role"] == "owner" and row["active"])

    def assert_can_assign_role(self, actor: dict[str, Any], role: str) -> None:
        """Creating an account with the owner role is an owner's decision."""
        if role == "owner":
            with self._tx() as conn:
                if not self._actor_is_owner(conn, actor):
                    raise PermissionError("Only an owner can grant the owner role.")

    def assert_can_manage_account(self, actor: dict[str, Any], user_id: int) -> None:
        """An owner's account (e.g. its password-setting invite) is managed only by an owner."""
        with self._tx() as conn:
            row = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError(f"User not found: {user_id}")
            if row["role"] == "owner" and not self._actor_is_owner(conn, actor):
                raise PermissionError("Only an owner can manage an owner's account.")

    def update_user(
        self,
        user_id: int,
        *,
        actor: dict[str, Any],
        role: str | None = None,
        active: bool | None = None,
    ) -> dict[str, Any]:
        with self._tx_immediate() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError(f"User not found: {user_id}")
            new_role = role if role is not None else row["role"]
            if new_role not in ("owner", "admin", "member", "customer"):
                raise ValueError("Role must be owner, admin, member, or customer.")
            new_active = int(active) if active is not None else row["active"]
            was_owner = row["role"] == "owner"
            loses_owner = was_owner and bool(row["active"]) and (new_role != "owner" or not new_active)
            gains_owner = new_role == "owner" and not was_owner
            # Turning an owner account on or off, in either direction, is an owner's decision.
            owner_active_changes = was_owner and bool(new_active) != bool(row["active"])
            if (gains_owner or loses_owner or owner_active_changes or (was_owner and new_role != "owner")) \
                    and not self._actor_is_owner(conn, actor):
                raise PermissionError("Only an owner can grant or remove the owner role, or activate or deactivate an owner.")
            if loses_owner:
                others = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'owner' AND active = 1 AND id != ?", (user_id,)
                ).fetchone()[0]
                if others == 0:
                    raise ValueError("The last owner cannot be demoted or deactivated.")
            conn.execute("UPDATE users SET role = ?, active = ? WHERE id = ?", (new_role, new_active, user_id))
            if new_role in ("owner", "admin"):
                grant_admin_defaults(conn, user_id)
            if not new_active:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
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
        if is_account_app_route(norm):
            # Keep the standalone password-management CLI independent of pool modules.
            from shared.app_ids import APP_ID, LOCAL_IDS

            app_id = norm.removeprefix("/apps/")
            if not APP_ID.fullmatch(app_id) or app_id in LOCAL_IDS:
                raise ValueError("Invalid or reserved browser app ID.")
            if is_public or target_url.strip():
                raise ValueError("Account applications require a private grant and no target URL.")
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
            if not is_account_app_route(norm):
                conn.execute(
                    "INSERT OR IGNORE INTO user_route_access (user_id, route_id) "
                    "SELECT id, ? FROM users WHERE role IN ('owner', 'admin')",
                    (rid,),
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
            if is_account_app_route(row["slug"]) and (is_public or (target_url or "").strip()):
                raise ValueError("Account applications require a private grant and no target URL.")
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
            if not user["active"]:
                raise ValueError("Route grants can only be edited for active accounts.")

            # Validate the entire review against current state before changing any row.
            for change in changes:
                rid = change["route_id"]
                route = conn.execute("SELECT * FROM routes WHERE id = ?", (rid,)).fetchone()
                if route is None:
                    raise KeyError(f"Route not found: {rid}")
                if user["role"] in ("owner", "admin") and not is_account_app_route(route["slug"]):
                    raise ValueError("Only individual app grants can be edited for administrators.")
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
