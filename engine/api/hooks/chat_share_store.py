"""Shared SymonChat conversations: read-only snapshots behind unguessable links.

Chats live only in the owner's browser. Pressing Share saves a cleaned copy here; anyone with the link can read
that copy, and only its owner (or an admin) can update it or stop sharing it.

What a snapshot keeps, and what it never keeps:
- kept: message role (user/assistant), text, the meta line, RavenCalc cards (request/result/plot only), and
  tool-run chips (tool label, status, latency);
- dropped: reasoning, uploaded images and files (replaced by a note), connector previews, suggestion drafts,
  account data and anything else the browser stored alongside a message. The owner is stored by user id only
  and is never returned by the public read.

Limits: 200 messages, 100,000 characters per message, 1.5 MB per snapshot, 500 active links per user.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = REPO_ROOT / "engine" / "api" / "data" / "chat_shares.sqlite3"

MAX_MESSAGES = 200
MAX_MESSAGE_CHARS = 100_000
MAX_SNAPSHOT_BYTES = 1_500_000
MAX_ACTIVE_PER_USER = 500
MAX_TITLE_CHARS = 120
MAX_WRITES_PER_HOUR = 30  # link creates + updates, per user
MAX_REQUEST_BYTES = 4_000_000  # raw request body cap, enforced by the route before parsing
DEFAULT_MAX_TOTAL_BYTES = 256 * 1024 * 1024  # 256 MiB total active snapshot storage across all users
SHARE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")


def max_total_bytes() -> int:
    """Global cap on total active snapshot bytes across all users (SYMON_CHAT_SHARE_MAX_TOTAL_BYTES)."""
    raw = os.environ.get("SYMON_CHAT_SHARE_MAX_TOTAL_BYTES", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_MAX_TOTAL_BYTES

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chat_shares (
    id TEXT PRIMARY KEY,
    owner_user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    revoked_at REAL
);
CREATE INDEX IF NOT EXISTS chat_shares_owner ON chat_shares (owner_user_id, revoked_at);
CREATE TABLE IF NOT EXISTS chat_share_writes (
    owner_user_id INTEGER NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_share_writes_owner ON chat_share_writes (owner_user_id, at);
"""


class ChatShareError(ValueError):
    """A share request the caller can fix (too large, malformed, over the limit)."""


class ChatShareRateLimited(ChatShareError):
    """Too many link creates/updates in the last hour."""


def _text(value: Any, limit: int) -> str:
    s = value if isinstance(value, str) else ""
    return s[:limit]


def _clean_card(card: Any) -> dict[str, Any] | None:
    """RavenCalc cards only, and only the fields that render the result."""
    if not isinstance(card, dict) or card.get("app_id") != "ravencalc":
        return None
    kept: dict[str, Any] = {"app_id": "ravencalc", "kind": _text(card.get("kind"), 20) or "compute",
                            "title": _text(card.get("title"), 200), "standalone_href": "/calculate/"}
    for key in ("request", "input", "result", "plot", "check", "derivation", "assumed"):
        if isinstance(card.get(key), (dict, list)):
            kept[key] = card[key]
    for key in ("note", "approx", "engine"):
        if isinstance(card.get(key), str):
            kept[key] = card[key][:2000]
    if isinstance(card.get("exact"), bool):
        kept["exact"] = card["exact"]
    return kept


def _clean_tool_run(run: Any) -> dict[str, Any] | None:
    if not isinstance(run, dict):
        return None
    return {
        "connector_label": _text(run.get("connector_label") or run.get("connector_id"), 120),
        "tool_name": _text(run.get("tool_name"), 120),
        "status": _text(run.get("status"), 20),
        "connector_state": _text(run.get("connector_state"), 40),
        "read_only": bool(run.get("read_only", True)),
        "latency_ms": run.get("latency_ms") if isinstance(run.get("latency_ms"), (int, float)) else None,
    }


def clean_messages(messages: Any) -> list[dict[str, Any]]:
    """Reduce browser-side messages to what a public read-only copy may show."""
    if not isinstance(messages, list) or not messages:
        raise ChatShareError("there is nothing to share yet")
    if len(messages) > MAX_MESSAGES:
        raise ChatShareError(f"this chat has {len(messages)} messages; sharing is limited to {MAX_MESSAGES}")
    out: list[dict[str, Any]] = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        if m.get("suggestState") or m.get("guestAuthPrompt"):
            continue  # /suggest drafts and sign-in prompts are not part of the conversation
        content = m.get("content") if isinstance(m.get("content"), str) else ""
        if len(content) > MAX_MESSAGE_CHARS:
            raise ChatShareError(f"a message is over {MAX_MESSAGE_CHARS:,} characters")
        item: dict[str, Any] = {"role": m["role"], "content": content}
        if m.get("uploadPreview") or m.get("attachedFileNames") or m.get("attachments") or m.get("files"):
            item["attachment_note"] = "An attachment was sent with this message; it isn't included in shared links."
        if m["role"] == "assistant":
            if isinstance(m.get("meta"), str):
                item["meta"] = m["meta"][:200]
            cards = [c for c in (_clean_card(c) for c in (m.get("appCards") or [])) if c]
            if cards:
                item["appCards"] = cards
            runs = [r for r in (_clean_tool_run(r) for r in (m.get("toolExecutions") or [])) if r]
            if runs:
                item["toolExecutions"] = runs
        if item["content"] or item.get("appCards") or item.get("attachment_note"):
            out.append(item)
    if not out:
        raise ChatShareError("there is nothing to share yet")
    return out


class ChatShareStore:
    """Thread-safe SQLite store for shared-chat snapshots (file mode 0600)."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path or os.environ.get("SYMON_CHAT_SHARE_DB", str(DEFAULT_DB_PATH)))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        if not self.db_path.exists():
            fd = os.open(self.db_path, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
        os.chmod(self.db_path, 0o600)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            # Links stopped before revoke cleared their text: drop that text now (the id stays as a tombstone).
            conn.execute("UPDATE chat_shares SET title = '', snapshot_json = '' "
                         "WHERE revoked_at IS NOT NULL AND (snapshot_json != '' OR title != '')")

    @contextmanager
    def _connect(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        if immediate:
            conn = sqlite3.connect(self.db_path, timeout=10, isolation_level=None)
            conn.row_factory = sqlite3.Row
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
            return
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _enforce_total_storage_cap(
        conn: sqlite3.Connection, *, adding_bytes: int, replacing_bytes: int = 0
    ) -> None:
        cap = max_total_bytes()
        used = int(
            conn.execute(
                "SELECT COALESCE(SUM(LENGTH(CAST(snapshot_json AS BLOB))), 0) "
                "FROM chat_shares WHERE revoked_at IS NULL"
            ).fetchone()[0]
        )
        projected = max(0, used - replacing_bytes) + adding_bytes
        if projected > cap:
            raise ChatShareError(
                "shared chat storage is full; stop sharing older links or raise SYMON_CHAT_SHARE_MAX_TOTAL_BYTES"
            )

    @staticmethod
    def _record_write(conn: sqlite3.Connection, user_id: int, now: float) -> None:
        """Count this create/update against the user's hourly allowance (durable across restarts)."""
        conn.execute("DELETE FROM chat_share_writes WHERE at < ?", (now - 86400,))
        recent = conn.execute(
            "SELECT COUNT(*) FROM chat_share_writes WHERE owner_user_id = ? AND at > ?", (int(user_id), now - 3600)
        ).fetchone()[0]
        if recent >= MAX_WRITES_PER_HOUR:
            raise ChatShareRateLimited(
                f"you've shared or updated {recent} links in the last hour; please wait a while and try again")
        conn.execute("INSERT INTO chat_share_writes (owner_user_id, at) VALUES (?, ?)", (int(user_id), now))

    @staticmethod
    def _snapshot(title: Any, messages: Any) -> tuple[str, str]:
        clean_title = " ".join(_text(title, MAX_TITLE_CHARS * 2).split())[:MAX_TITLE_CHARS] or "SymonChat conversation"
        snapshot = json.dumps({"messages": clean_messages(messages)}, ensure_ascii=False, separators=(",", ":"))
        if len(snapshot.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise ChatShareError("this chat is too large to share (limit 1.5 MB)")
        return clean_title, snapshot

    def create(self, owner_user_id: int, *, title: Any, messages: Any) -> dict[str, Any]:
        clean_title, snapshot = self._snapshot(title, messages)
        snapshot_bytes = len(snapshot.encode("utf-8"))
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            active = conn.execute(
                "SELECT COUNT(*) FROM chat_shares WHERE owner_user_id = ? AND revoked_at IS NULL", (owner_user_id,)
            ).fetchone()[0]
            if active >= MAX_ACTIVE_PER_USER:
                raise ChatShareError(f"you have {active} shared links; stop sharing some before adding more")
            self._enforce_total_storage_cap(conn, adding_bytes=snapshot_bytes)
            self._record_write(conn, owner_user_id, now)
            share_id = secrets.token_urlsafe(16)  # 22 url-safe characters, 128 bits
            conn.execute(
                "INSERT INTO chat_shares (id, owner_user_id, title, snapshot_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (share_id, int(owner_user_id), clean_title, snapshot, now, now),
            )
        return {"id": share_id, "title": clean_title, "created_at": now, "updated_at": now}

    def _owned(self, conn: sqlite3.Connection, share_id: str, user_id: int, is_admin: bool) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM chat_shares WHERE id = ? AND revoked_at IS NULL", (share_id,)).fetchone()
        if row is None:
            raise KeyError(share_id)
        if int(row["owner_user_id"]) != int(user_id) and not is_admin:
            raise PermissionError(share_id)
        return row

    def update(self, share_id: str, user_id: int, *, title: Any, messages: Any) -> dict[str, Any]:
        """Replace the snapshot behind an existing link (owner only): the link stays the same.

        Admins get no override here: they may stop someone's link (revoke), never put their own words behind it.
        """
        clean_title, snapshot = self._snapshot(title, messages)
        snapshot_bytes = len(snapshot.encode("utf-8"))
        now = time.time()
        with self._lock, self._connect(immediate=True) as conn:
            row = self._owned(conn, share_id, user_id, is_admin=False)
            old_bytes = len(str(row["snapshot_json"] or "").encode("utf-8"))
            self._enforce_total_storage_cap(conn, adding_bytes=snapshot_bytes, replacing_bytes=old_bytes)
            self._record_write(conn, user_id, now)
            conn.execute("UPDATE chat_shares SET title = ?, snapshot_json = ?, updated_at = ? WHERE id = ?",
                         (clean_title, snapshot, now, share_id))
        return {"id": share_id, "title": clean_title, "created_at": float(row["created_at"]), "updated_at": now}

    def revoke(self, share_id: str, user_id: int, *, is_admin: bool = False) -> None:
        with self._lock, self._connect() as conn:
            self._owned(conn, share_id, user_id, is_admin)
            # Stopping a share deletes its title and messages; only the id, owner and dates remain.
            conn.execute("UPDATE chat_shares SET revoked_at = ?, title = '', snapshot_json = '' WHERE id = ?",
                         (time.time(), share_id))

    def get_public(self, share_id: str) -> dict[str, Any] | None:
        """The public read: title, dates and messages. Never the owner."""
        if not SHARE_ID_RE.match(share_id or ""):
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT title, snapshot_json, created_at, updated_at FROM chat_shares WHERE id = ? AND revoked_at IS NULL",
                (share_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": share_id,
            "title": row["title"],
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
            "messages": json.loads(row["snapshot_json"])["messages"],
        }

    def list_owned(self, user_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at FROM chat_shares WHERE owner_user_id = ? AND revoked_at IS NULL "
                "ORDER BY updated_at DESC",
                (int(user_id),),
            ).fetchall()
        return [{"id": r["id"], "title": r["title"], "created_at": float(r["created_at"]),
                 "updated_at": float(r["updated_at"])} for r in rows]


_STORE: ChatShareStore | None = None
_STORE_LOCK = threading.Lock()


def get_chat_share_store() -> ChatShareStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = ChatShareStore()
        return _STORE
