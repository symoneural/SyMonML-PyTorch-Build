"""
engine/api/hooks/teach_hook.py — Persistent SQLite + JSONL Interaction Memory & Modality Hook.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

STACK_ROOT = Path(__file__).resolve().parents[3]
API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = Path(os.environ.get("SYMON_MEMORY_DB", str(API_DATA_DIR / "symon_memory.sqlite3")))
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))
INTERACTIONS_JSONL = TRAINING_ROOT / "symon-322m-instruct/align/sessions/interactions.jsonl"


class TeachMemoryHook:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DB_PATH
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
        with self._tx() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS interactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_utc TEXT NOT NULL,
                    source TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    model_reply TEXT DEFAULT '',
                    desired_response TEXT NOT NULL,
                    tags TEXT DEFAULT '',
                    applied_update INTEGER DEFAULT 0,
                    loss_before REAL,
                    loss_after REAL
                );

                CREATE INDEX IF NOT EXISTS idx_interactions_ts
                    ON interactions(timestamp_utc DESC);
                """
            )
            conn.commit()

    def record_interaction(
        self,
        *,
        prompt: str,
        desired_response: str,
        model_reply: str = "",
        source: str = "portal",
        tags: str = "",
        applied_update: bool = False,
        loss_before: float | None = None,
        loss_after: float | None = None,
    ) -> dict:
        ts = datetime.now(timezone.utc).isoformat()
        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO interactions
                    (timestamp_utc, source, prompt, model_reply, desired_response, tags, applied_update, loss_before, loss_after)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, source, prompt, model_reply, desired_response, tags, int(applied_update), loss_before, loss_after),
            )
            row_id = cur.lastrowid
            conn.commit()

        # Mirror cleanly to training JSONL if training repo exists (unless disabled in tests)
        if os.environ.get("SYMON_MIRROR_JSONL", "1") != "0" and INTERACTIONS_JSONL.parent.exists():
            record = {
                "timestamp_utc": ts,
                "source": source,
                "prompt": prompt,
                "model_reply": model_reply,
                "correction": desired_response,
                "tags": tags,
                "applied_update": applied_update,
            }
            with INTERACTIONS_JSONL.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")

        return {
            "id": row_id,
            "timestamp_utc": ts,
            "source": source,
            "prompt": prompt,
            "desired_response": desired_response,
            "applied_update": applied_update,
            "loss_before": loss_before,
            "loss_after": loss_after,
        }

    def search(self, query: str = "", limit: int = 25) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with self._tx() as conn:
            if query.strip():
                like = f"%{query.strip()}%"
                rows = conn.execute(
                    """
                    SELECT * FROM interactions
                    WHERE prompt LIKE ? OR desired_response LIKE ? OR tags LIKE ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM interactions ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    def count(self) -> int:
        with self._tx() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM interactions").fetchone()[0])

    @staticmethod
    def modality_capabilities() -> dict:
        return {
            "audio_capture": shutil.which("arecord") is not None,
            "tts_piper": shutil.which("piper") is not None,
            "tts_espeak": shutil.which("espeak-ng") is not None or shutil.which("espeak") is not None,
            "screen_capture": shutil.which("spectacle") is not None or shutil.which("scrot") is not None,
            "webcam_ffmpeg": shutil.which("ffmpeg") is not None,
        }
