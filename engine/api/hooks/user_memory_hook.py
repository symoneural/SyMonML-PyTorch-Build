"""Per-user consent-gated persistent automatic memory hook (SQLite WAL).

Strictly isolated by `user_id` on every SQL query (`WHERE user_id = ?`).
Defaults to `consent_enabled = False` so no customer facts are persisted
automatically until explicit user opt-in.
"""
from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_USER_MEMORY_DB = Path(os.environ.get("SYMON_USER_MEMORY_DB", str(API_DATA_DIR / "user_memory.sqlite3")))

_MAX_KEY_LEN = 64
_MAX_VAL_LEN = 256
_MAX_FACTS_PER_USER = 100

_DO_NOT_SAVE_RE = re.compile(
    r"\b(?:do\s+not\s+save|don't\s+save|do\s+not\s+remember|don't\s+remember|ephemeral|off\s+the\s+record)\b",
    re.IGNORECASE,
)
_DELETE_ALL_RE = re.compile(
    r"\b(?:forget|delete|clear|wipe)\s+(?:all\s+)?(?:my\s+)?memor(?:y|ies)\b",
    re.IGNORECASE,
)
_DELETE_KEY_RE = re.compile(
    r"\b(?:forget|delete|remove)\s+(?:my\s+)?([a-zA-Z][a-zA-Z0-9_\- ]{1,40})\b",
    re.IGNORECASE,
)
_SWITCH_UPDATE_RE = re.compile(
    r"\b(?:i\s+)?(?:switched|changed|updated|moved)\s+(?:my\s+)?([a-zA-Z][a-zA-Z0-9_\- ]{1,40}?)\s+(?:from\s+.+?\s+)?to\s+([^.!?\n]{1,120})",
    re.IGNORECASE,
)
_PREF_SET_RE = re.compile(
    r"\b(?:remember\s+(?:that\s+)?)?my\s+(?:current\s+)?([a-zA-Z][a-zA-Z0-9_\- ]{1,40}?)\s+is\s+([^.!?\n]{1,120})",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_key(raw: str) -> str:
    k = re.sub(r"[^a-z0-9]+", "_", (raw or "").strip().lower()).strip("_")
    return k[:_MAX_KEY_LEN]


def _normalize_val(raw: str) -> str:
    return " ".join((raw or "").strip().split())[:_MAX_VAL_LEN]


class UserMemoryHook:
    """Consent-gated, user-isolated SQLite WAL memory store."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_USER_MEMORY_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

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
        with self._tx() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_memory_preferences (
                    user_id INTEGER PRIMARY KEY,
                    consent_enabled INTEGER NOT NULL DEFAULT 0,
                    updated_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    fact_key TEXT NOT NULL,
                    fact_value TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'auto',
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL,
                    UNIQUE(user_id, fact_key)
                );

                CREATE INDEX IF NOT EXISTS idx_user_memories_uid_ts
                    ON user_memories(user_id, updated_utc DESC);
                """
            )

    def get_consent(self, user_id: int) -> bool:
        uid = int(user_id)
        with self._tx() as conn:
            row = conn.execute(
                "SELECT consent_enabled FROM user_memory_preferences WHERE user_id = ?",
                (uid,),
            ).fetchone()
        return bool(row["consent_enabled"]) if row else False

    def set_consent(self, user_id: int, enabled: bool) -> dict[str, Any]:
        uid = int(user_id)
        ts = _utc_now()
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO user_memory_preferences (user_id, consent_enabled, updated_utc)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    consent_enabled = excluded.consent_enabled,
                    updated_utc = excluded.updated_utc
                """,
                (uid, int(bool(enabled)), ts),
            )
        return {"user_id": uid, "consent_enabled": bool(enabled), "updated_utc": ts}

    def upsert_fact(
        self,
        user_id: int,
        fact_key: str,
        fact_value: str,
        *,
        require_consent: bool = True,
        source: str = "auto",
    ) -> dict[str, Any]:
        uid = int(user_id)
        if require_consent and not self.get_consent(uid):
            raise PermissionError("User has not enabled automatic memory consent.")
        key = _normalize_key(fact_key)
        val = _normalize_val(fact_value)
        if not key or not val:
            raise ValueError("Memory fact_key and fact_value must be non-empty.")
        ts = _utc_now()
        with self._tx() as conn:
            existing = conn.execute(
                "SELECT id FROM user_memories WHERE user_id = ? AND fact_key = ?",
                (uid, key),
            ).fetchone()
            if existing is None:
                cnt = int(conn.execute("SELECT COUNT(*) FROM user_memories WHERE user_id = ?", (uid,)).fetchone()[0])
                if cnt >= _MAX_FACTS_PER_USER:
                    raise ValueError(f"User memory limit ({_MAX_FACTS_PER_USER}) reached.")
            conn.execute(
                """
                INSERT INTO user_memories (user_id, fact_key, fact_value, source, created_utc, updated_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, fact_key) DO UPDATE SET
                    fact_value = excluded.fact_value,
                    source = excluded.source,
                    updated_utc = excluded.updated_utc
                """,
                (uid, key, val, str(source)[:32], ts, ts),
            )
            row = conn.execute(
                "SELECT id, user_id, fact_key, fact_value, source, created_utc, updated_utc FROM user_memories WHERE user_id = ? AND fact_key = ?",
                (uid, key),
            ).fetchone()
        return dict(row)

    def list_facts(self, user_id: int, query: str = "", limit: int = 30) -> list[dict[str, Any]]:
        uid = int(user_id)
        lim = max(1, min(int(limit), _MAX_FACTS_PER_USER))
        q = (query or "").strip()
        with self._tx() as conn:
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """
                    SELECT id, user_id, fact_key, fact_value, source, created_utc, updated_utc
                    FROM user_memories
                    WHERE user_id = ? AND (fact_key LIKE ? OR fact_value LIKE ?)
                    ORDER BY updated_utc DESC, id DESC
                    LIMIT ?
                    """,
                    (uid, like, like, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, user_id, fact_key, fact_value, source, created_utc, updated_utc
                    FROM user_memories
                    WHERE user_id = ?
                    ORDER BY updated_utc DESC, id DESC
                    LIMIT ?
                    """,
                    (uid, lim),
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_fact(self, user_id: int, fact_key: str) -> bool:
        uid = int(user_id)
        key = _normalize_key(fact_key)
        if not key:
            return False
        with self._tx() as conn:
            cur = conn.execute(
                "DELETE FROM user_memories WHERE user_id = ? AND fact_key = ?",
                (uid, key),
            )
            return cur.rowcount > 0

    def delete_all_facts(self, user_id: int) -> int:
        uid = int(user_id)
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM user_memories WHERE user_id = ?", (uid,))
            return int(cur.rowcount)

    def extract_and_apply_turn(self, user_id: int, user_text: str) -> dict[str, Any]:
        """Apply explicit user-turn memory mutations safely respecting opt-in consent and opt-out phrases."""
        uid = int(user_id)
        text = (user_text or "").strip()
        if not text:
            return {"action": "noop", "reason": "empty"}
        if _DELETE_ALL_RE.search(text):
            n = self.delete_all_facts(uid)
            return {"action": "deleted_all", "count": n}
        m_del = _DELETE_KEY_RE.search(text)
        if m_del:
            key = _normalize_key(m_del.group(1))
            removed = self.delete_fact(uid, key)
            return {"action": "deleted_key", "key": key, "removed": removed}
        if _DO_NOT_SAVE_RE.search(text):
            return {"action": "skipped", "reason": "ephemeral_opt_out"}
        if not self.get_consent(uid):
            return {"action": "skipped", "reason": "consent_disabled"}

        m_upd = _SWITCH_UPDATE_RE.search(text)
        if m_upd:
            rec = self.upsert_fact(uid, m_upd.group(1), m_upd.group(2), require_consent=True, source="auto_update")
            return {"action": "upserted", "record": rec}

        m_set = _PREF_SET_RE.search(text)
        if m_set:
            rec = self.upsert_fact(uid, m_set.group(1), m_set.group(2), require_consent=True, source="auto_set")
            return {"action": "upserted", "record": rec}

        return {"action": "noop", "reason": "no_memory_intent"}

    def format_context_block(self, user_id: int, limit: int = 20) -> str:
        """Render strictly user-scoped memory block for model context injection."""
        uid = int(user_id)
        if not self.get_consent(uid):
            return ""
        facts = self.list_facts(uid, limit=limit)
        if not facts:
            return ""
        lines = [f"- {f['fact_key']}: {f['fact_value']}" for f in facts]
        return "Verified User Memory (scoped strictly to current authenticated user):\n" + "\n".join(lines)
