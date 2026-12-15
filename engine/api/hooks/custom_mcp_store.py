"""Per-user custom MCP server registry, OAuth token store, and one-time OAuth state store.

Storage model:
  - A dedicated SQLite file (default `engine/api/data/custom_mcp.sqlite3`), created with mode 0600
    inside the 0700 engine data directory, the same protection level as `symon_auth.sqlite3`.
  - Tokens are stored in plaintext columns: the engine deliberately has no third-party crypto
    dependency, and hand-rolled encryption is not acceptable. The file is excluded from backups
    (`backup_hook` uses an explicit file list) and from SymonCloud uploads (`*.sqlite3` is refused).
  - Every read and write is scoped by `user_id`; there is no cross-user accessor except the
    admin listing, which never returns token material.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = REPO_ROOT / "engine" / "api" / "data" / "custom_mcp.sqlite3"

MAX_SERVERS_PER_USER = 20
OAUTH_STATE_TTL_SEC = 600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS custom_mcp_servers (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    auth_mode TEXT NOT NULL DEFAULT 'none',
    enabled INTEGER NOT NULL DEFAULT 1,
    consent_at TEXT NOT NULL,
    oauth_json TEXT NOT NULL DEFAULT '{}',
    tools_json TEXT NOT NULL DEFAULT '[]',
    last_error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (user_id, url)
);
CREATE INDEX IF NOT EXISTS idx_custom_mcp_servers_user ON custom_mcp_servers(user_id);
CREATE TABLE IF NOT EXISTS custom_mcp_tokens (
    server_id TEXT PRIMARY KEY REFERENCES custom_mcp_servers(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL DEFAULT '',
    token_type TEXT NOT NULL DEFAULT 'Bearer',
    scope TEXT NOT NULL DEFAULT '',
    expires_at REAL NOT NULL DEFAULT 0,
    obtained_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS custom_mcp_oauth_states (
    state TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    server_id TEXT NOT NULL REFERENCES custom_mcp_servers(id) ON DELETE CASCADE,
    code_verifier TEXT NOT NULL,
    redirect_uri TEXT NOT NULL,
    expires_at REAL NOT NULL
);
"""


class CustomMcpStore:
    """Thread-safe SQLite persistence for user-added MCP servers and their OAuth tokens."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path or os.environ.get("SYMON_CUSTOM_MCP_DB", str(DEFAULT_DB_PATH)))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        if not self.db_path.exists():
            fd = os.open(self.db_path, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
        os.chmod(self.db_path, 0o600)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, commit on success (roll back on error), and always close it."""
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _server_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "user_id": int(row["user_id"]),
            "name": row["name"],
            "description": row["description"],
            "url": row["url"],
            "auth_mode": row["auth_mode"],
            "enabled": bool(row["enabled"]),
            "consent_at": row["consent_at"],
            "oauth": json.loads(row["oauth_json"] or "{}"),
            "tools": json.loads(row["tools_json"] or "[]"),
            "last_error": row["last_error"],
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    # ---- servers -------------------------------------------------------------------------------

    def add_server(
        self,
        user_id: int,
        *,
        name: str,
        description: str,
        url: str,
        auth_mode: str,
        oauth: dict[str, Any],
        tools: list[dict[str, Any]],
        consent_at: str,
    ) -> dict[str, Any]:
        now = time.time()
        sid = secrets.token_hex(6)
        with self._lock, self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM custom_mcp_servers WHERE user_id = ?", (user_id,)).fetchone()[0]
            if count >= MAX_SERVERS_PER_USER:
                raise ValueError(f"Limit reached: remove a server before adding more than {MAX_SERVERS_PER_USER}.")
            try:
                conn.execute(
                    "INSERT INTO custom_mcp_servers (id, user_id, name, description, url, auth_mode, enabled, consent_at,"
                    " oauth_json, tools_json, last_error, created_at, updated_at) VALUES (?,?,?,?,?,?,1,?,?,?,'',?,?)",
                    (sid, user_id, name, description, url, auth_mode, consent_at, json.dumps(oauth), json.dumps(tools), now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("You have already added this server URL.") from exc
        return self.get_server(user_id, sid)  # type: ignore[return-value]

    def get_server(self, user_id: int, server_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM custom_mcp_servers WHERE id = ? AND user_id = ?", (server_id, user_id)
            ).fetchone()
        return self._server_row(row) if row else None

    def list_servers(self, user_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM custom_mcp_servers WHERE user_id = ? ORDER BY created_at", (user_id,)
            ).fetchall()
        return [self._server_row(r) for r in rows]

    def list_all_servers(self) -> list[dict[str, Any]]:
        """Admin view across users. Never includes token material."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM custom_mcp_servers ORDER BY user_id, created_at").fetchall()
            connected = {r[0] for r in conn.execute("SELECT server_id FROM custom_mcp_tokens").fetchall()}
        out = []
        for r in rows:
            item = self._server_row(r)
            item["connected"] = item["id"] in connected
            out.append(item)
        return out

    def update_server(self, user_id: int, server_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"tools": "tools_json", "last_error": "last_error", "oauth": "oauth_json", "enabled": "enabled"}
        sets, vals = [], []
        for key, value in fields.items():
            col = allowed.get(key)
            if col is None:
                raise KeyError(f"Field not updatable: {key}")
            if key in ("tools", "oauth"):
                value = json.dumps(value)
            elif key == "enabled":
                value = 1 if value else 0
            sets.append(f"{col} = ?")
            vals.append(value)
        if not sets:
            return self.get_server(user_id, server_id)
        sets.append("updated_at = ?")
        vals.append(time.time())
        with self._lock, self._connect() as conn:
            conn.execute(
                f"UPDATE custom_mcp_servers SET {', '.join(sets)} WHERE id = ? AND user_id = ?",
                (*vals, server_id, user_id),
            )
        return self.get_server(user_id, server_id)

    def delete_server(self, user_id: int, server_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_mcp_servers WHERE id = ? AND user_id = ?", (server_id, user_id))
            return cur.rowcount > 0

    # ---- tokens --------------------------------------------------------------------------------

    def save_tokens(self, user_id: int, server_id: str, token: dict[str, Any]) -> None:
        now = time.time()
        expires_in = token.get("expires_in")
        expires_at = now + float(expires_in) if isinstance(expires_in, (int, float)) and expires_in > 0 else 0.0
        with self._lock, self._connect() as conn:
            prev = conn.execute(
                "SELECT refresh_token FROM custom_mcp_tokens WHERE server_id = ? AND user_id = ?", (server_id, user_id)
            ).fetchone()
            refresh = str(token.get("refresh_token") or (prev["refresh_token"] if prev else "") or "")
            conn.execute(
                "INSERT INTO custom_mcp_tokens (server_id, user_id, access_token, refresh_token, token_type, scope,"
                " expires_at, obtained_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(server_id) DO UPDATE SET"
                " access_token=excluded.access_token, refresh_token=excluded.refresh_token, token_type=excluded.token_type,"
                " scope=excluded.scope, expires_at=excluded.expires_at, obtained_at=excluded.obtained_at",
                (
                    server_id,
                    user_id,
                    str(token["access_token"]),
                    refresh,
                    str(token.get("token_type") or "Bearer"),
                    str(token.get("scope") or ""),
                    expires_at,
                    now,
                ),
            )

    def get_tokens(self, user_id: int, server_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM custom_mcp_tokens WHERE server_id = ? AND user_id = ?", (server_id, user_id)
            ).fetchone()
        if not row:
            return None
        return {k: row[k] for k in row.keys()}

    def delete_tokens(self, user_id: int, server_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM custom_mcp_tokens WHERE server_id = ? AND user_id = ?", (server_id, user_id))

    # ---- one-time OAuth states -----------------------------------------------------------------

    def create_state(self, user_id: int, server_id: str, *, code_verifier: str, redirect_uri: str) -> str:
        state = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM custom_mcp_oauth_states WHERE expires_at < ?", (now,))
            conn.execute(
                "INSERT INTO custom_mcp_oauth_states (state, user_id, server_id, code_verifier, redirect_uri, expires_at)"
                " VALUES (?,?,?,?,?,?)",
                (state, user_id, server_id, code_verifier, redirect_uri, now + OAUTH_STATE_TTL_SEC),
            )
        return state

    def consume_state(self, state: str) -> dict[str, Any] | None:
        """Atomically fetch and delete a state. Expired or unknown states return None."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM custom_mcp_oauth_states WHERE state = ?", (state,)).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM custom_mcp_oauth_states WHERE state = ?", (state,))
        if float(row["expires_at"]) < time.time():
            return None
        return {k: row[k] for k in row.keys()}
