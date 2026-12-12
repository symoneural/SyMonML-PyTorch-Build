"""
engine/api/hooks/feedback_hook.py — First-Party /suggest Feedback & Admin Inbox Store
=======================================================================================
Zero-dependency SQLite store (`engine/api/data/symon_feedback.sqlite3`) powering the
zero-token `/suggest` feedback workflow and centralized owner/admin inbox for Garrett & Ben.

Security & Anti-Spam Guarantees:
  - Strict customer isolation: customers can submit and inspect only their own submissions'
    status; admin notes, IPs, and other users' entries are accessible ONLY to owner/admin.
  - Zero token cost: organizing and submitting feedback NEVER touches billing wallets.
  - Informed conversation consent: `conversation_id`, `conversation_title`, and sanitized
    `conversation_excerpt` are persisted ONLY when `conversation_consent` is explicitly True.
  - Multi-layer anti-spam & deduplication: rejects duplicate normalized submissions within
    24h (`DuplicateFeedbackError`), enforces rolling burst + daily + per-IP caps
    (`RateLimitFeedbackError`), and supports idempotent double-click keys cleanly.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
FEEDBACK_DB_PATH = Path(os.environ.get("SYMON_FEEDBACK_DB", str(API_DATA_DIR / "symon_feedback.sqlite3")))

VALID_CATEGORIES: dict[str, str] = {
    "feature_request": "Feature Request",
    "bug_report": "Bug Report",
    "improvement": "Improvement",
    "general_feedback": "General Feedback",
}

VALID_STATUSES: dict[str, str] = {
    "new": "New",
    "triaged": "Triaged",
    "in_progress": "In Progress",
    "resolved": "Resolved",
    "declined": "Declined",
}

DEFAULT_DEDUP_WINDOW_SEC = 24 * 3600
DEFAULT_BURST_WINDOW_SEC = 10 * 60
DEFAULT_BURST_MAX = 5
DEFAULT_DAILY_MAX = 15
DEFAULT_IP_WINDOW_SEC = 3600
DEFAULT_IP_MAX = 15

_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DATA_IMAGE_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=]+")
_SUGGEST_PREFIX_RE = re.compile(r"^\s*/suggest(?:\s+|$)", re.IGNORECASE)

_BUG_RE = re.compile(
    r"\b(bug|broken|error|crash|crashes|crashing|freeze|freezes|froze|fail|fails|failed|failure|"
    r"500|404|402|401|glitch|stuck|hang|hangs|doesn'?t work|does not work|not working|clip|clips|"
    r"overflow|overlap|wrong|incorrect|missing)\b",
    re.IGNORECASE,
)
_IMPROVE_RE = re.compile(
    r"\b(improve|improvement|better|cleaner|faster|slower|polish|streamline|simplify|clarify|"
    r"readability|contrast|spacing|compact|tooltip|label|wording|mobile|responsive|ux|ui|easier)\b",
    re.IGNORECASE,
)
_FEATURE_RE = re.compile(
    r"\b(feature|request|add|support|integrate|integration|allow|ability\s+to|export|import|"
    r"shortcut|dark\s+mode|new\s+tool|connector|plugin|would\s+love|wish|please\s+build)\b",
    re.IGNORECASE,
)


class FeedbackValidationError(ValueError):
    """Raised when feedback content or fields violate schema rules."""


class DuplicateFeedbackError(ValueError):
    """Raised when a duplicate suggestion was already submitted recently."""

    def __init__(self, message: str, *, ticket_ref: str = "") -> None:
        self.ticket_ref = ticket_ref
        super().__init__(message)


class RateLimitFeedbackError(ValueError):
    """Raised when per-user or per-IP spam throttling triggers."""

    def __init__(self, message: str, *, retry_after_seconds: int = 60) -> None:
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        super().__init__(message)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_text(raw: str | None, max_len: int) -> str:
    txt = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    if len(txt) > max_len:
        txt = txt[:max_len].rstrip()
    return txt


def _sanitize_excerpt(raw: str | None, max_len: int = 2400) -> str:
    txt = _DATA_IMAGE_RE.sub("[image omitted]", str(raw or ""))
    return _clean_text(txt, max_len)


def _is_low_entropy_spam(text: str) -> bool:
    """Detect repetitive character/word spam such as 'aaaaaaaaaaaa'."""
    collapsed = re.sub(r"\s+", "", text.lower())
    if len(collapsed) < 6:
        return True
    if len(set(collapsed)) <= 2 and len(collapsed) >= 8:
        return True
    return False


def classify_category(text: str, hint: str = "") -> str:
    """Infer feedback category deterministically from explicit hint or prompt phrasing."""
    clean_hint = str(hint or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "feature": "feature_request",
        "bug": "bug_report",
        "general": "general_feedback",
    }
    clean_hint = aliases.get(clean_hint, clean_hint)
    if clean_hint in VALID_CATEGORIES:
        return clean_hint

    src = str(text or "")
    if _BUG_RE.search(src):
        return "bug_report"
    if _FEATURE_RE.search(src):
        return "feature_request"
    if _IMPROVE_RE.search(src):
        return "improvement"
    return "general_feedback"


def organize_feedback(
    raw_text: str,
    *,
    category_hint: str = "",
    conversation_title: str = "",
) -> dict[str, Any]:
    """Zero-token deterministic organizer converting free-form input into a structured draft."""
    stripped = _SUGGEST_PREFIX_RE.sub("", str(raw_text or "")).strip()
    cleaned = _clean_text(stripped, 4000)
    if not cleaned:
        return {
            "needs_details": True,
            "category": classify_category("", hint=category_hint),
            "category_label": VALID_CATEGORIES[classify_category("", hint=category_hint)],
            "title": "",
            "description": "",
            "categories": [{"id": k, "label": v} for k, v in VALID_CATEGORIES.items()],
        }

    category = classify_category(cleaned, hint=category_hint)
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), cleaned)
    first_sentence = re.split(r"(?<=[.!?])\s+", first_line, maxsplit=1)[0].strip()
    title_cand = first_sentence if len(first_sentence) >= 8 else first_line
    title_cand = re.sub(r"^(feature|bug|improvement|feedback)\s*:\s*", "", title_cand, flags=re.IGNORECASE).strip()
    if len(title_cand) > 96:
        title_cand = title_cand[:93].rsplit(" ", 1)[0].strip() + "..."

    desc = cleaned
    if conversation_title and len(desc) < 20:
        desc = f"{desc} (context: {conversation_title})"

    return {
        "needs_details": False,
        "category": category,
        "category_label": VALID_CATEGORIES[category],
        "title": title_cand,
        "description": desc,
        "categories": [{"id": k, "label": v} for k, v in VALID_CATEGORIES.items()],
    }


class FeedbackInboxHook:
    """Thread-safe SQLite store for `/suggest` submissions and centralized admin inbox."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or os.environ.get("SYMON_FEEDBACK_DB", str(FEEDBACK_DB_PATH)))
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
                CREATE TABLE IF NOT EXISTS feedback_submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_ref TEXT NOT NULL DEFAULT '',
                    user_id INTEGER NOT NULL,
                    user_email TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new',
                    admin_note TEXT NOT NULL DEFAULT '',
                    reviewed_by_email TEXT NOT NULL DEFAULT '',
                    conversation_consent INTEGER NOT NULL DEFAULT 0,
                    conversation_id TEXT NOT NULL DEFAULT '',
                    conversation_title TEXT NOT NULL DEFAULT '',
                    conversation_excerpt TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'chat_suggest',
                    idempotency_key TEXT NOT NULL DEFAULT '',
                    dedup_hash TEXT NOT NULL,
                    client_ip TEXT NOT NULL DEFAULT '',
                    created_epoch REAL NOT NULL,
                    created_utc TEXT NOT NULL,
                    updated_utc TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_feedback_user_time
                    ON feedback_submissions(user_id, created_epoch DESC);

                CREATE INDEX IF NOT EXISTS idx_feedback_status_time
                    ON feedback_submissions(status, created_epoch DESC);

                CREATE INDEX IF NOT EXISTS idx_feedback_dedup
                    ON feedback_submissions(user_id, dedup_hash, created_epoch DESC);

                CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_user_idem
                    ON feedback_submissions(user_id, idempotency_key)
                    WHERE idempotency_key != '';
                """
            )
            conn.commit()

    def _format_row(self, row: sqlite3.Row, *, include_admin: bool = False) -> dict[str, Any]:
        consent = bool(row["conversation_consent"])
        item: dict[str, Any] = {
            "id": int(row["id"]),
            "ticket_ref": row["ticket_ref"],
            "category": row["category"],
            "category_label": VALID_CATEGORIES.get(row["category"], row["category"]),
            "title": row["title"],
            "description": row["description"],
            "status": row["status"],
            "status_label": VALID_STATUSES.get(row["status"], row["status"]),
            "conversation_consent": consent,
            "conversation_id": row["conversation_id"] if consent else "",
            "conversation_title": row["conversation_title"] if consent else "",
            "created_utc": row["created_utc"],
            "updated_utc": row["updated_utc"],
        }
        if include_admin:
            item.update(
                {
                    "user_id": int(row["user_id"]),
                    "user_email": row["user_email"],
                    "source": row["source"],
                    "admin_note": row["admin_note"],
                    "reviewed_by_email": row["reviewed_by_email"],
                    "conversation_excerpt": row["conversation_excerpt"] if consent else "",
                }
            )
        return item

    def submit_feedback(
        self,
        *,
        user_id: int,
        user_email: str,
        category: str,
        title: str,
        description: str,
        conversation_consent: bool = False,
        conversation_id: str = "",
        conversation_title: str = "",
        conversation_excerpt: str = "",
        source: str = "chat_suggest",
        idempotency_key: str = "",
        client_ip: str = "",
        burst_max: int | None = None,
        burst_window_sec: int | None = None,
        daily_max: int | None = None,
        dedup_window_sec: int | None = None,
    ) -> dict[str, Any]:
        clean_cat = str(category or "").strip().lower()
        if clean_cat not in VALID_CATEGORIES:
            raise FeedbackValidationError(
                f"Category must be one of: {', '.join(VALID_CATEGORIES.keys())}."
            )

        clean_title = _clean_text(title, 160)
        clean_desc = _clean_text(description, 4000)
        if len(clean_title) < 4:
            raise FeedbackValidationError("Please provide a clear title (at least 4 characters).")
        if len(clean_desc) < 8:
            raise FeedbackValidationError("Please include a bit more detail (at least 8 characters).")
        if _is_low_entropy_spam(clean_desc) or _is_low_entropy_spam(clean_title):
            raise FeedbackValidationError("Submission looks like repetitive placeholder text. Please describe your suggestion.")

        clean_idem = _clean_text(idempotency_key, 120)
        clean_source = _clean_text(source or "chat_suggest", 40) or "chat_suggest"
        clean_ip = _clean_text(client_ip, 64)

        consent_flag = 1 if conversation_consent else 0
        c_id = _clean_text(conversation_id, 80) if consent_flag else ""
        c_title = _clean_text(conversation_title, 160) if consent_flag else ""
        c_excerpt = _sanitize_excerpt(conversation_excerpt, 2400) if consent_flag else ""

        norm_title = " ".join(clean_title.lower().split())
        norm_desc = " ".join(clean_desc.lower().split())
        dedup_hash = hashlib.sha256(f"{int(user_id)}|{clean_cat}|{norm_title}|{norm_desc}".encode("utf-8")).hexdigest()

        now_ep = time.time()
        now_iso = _utc_now_iso()
        b_max = max(1, int(burst_max if burst_max is not None else os.environ.get("SYMON_FEEDBACK_BURST_MAX", DEFAULT_BURST_MAX)))
        b_win = max(5, int(burst_window_sec if burst_window_sec is not None else DEFAULT_BURST_WINDOW_SEC))
        d_max = max(b_max, int(daily_max if daily_max is not None else DEFAULT_DAILY_MAX))
        d_win = max(60, int(dedup_window_sec if dedup_window_sec is not None else DEFAULT_DEDUP_WINDOW_SEC))

        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")

            if clean_idem:
                idem_row = conn.execute(
                    "SELECT * FROM feedback_submissions WHERE user_id = ? AND idempotency_key = ?",
                    (int(user_id), clean_idem),
                ).fetchone()
                if idem_row is not None:
                    out = self._format_row(idem_row, include_admin=False)
                    out["idempotent_replay"] = True
                    return out

            dup_row = conn.execute(
                """
                SELECT ticket_ref FROM feedback_submissions
                WHERE user_id = ? AND dedup_hash = ? AND created_epoch >= ?
                ORDER BY id DESC LIMIT 1
                """,
                (int(user_id), dedup_hash, now_ep - d_win),
            ).fetchone()
            if dup_row is not None:
                ref = dup_row["ticket_ref"] or "your recent submission"
                raise DuplicateFeedbackError(
                    f"This suggestion matches a recent submission ({ref}). Check its status in your feedback list.",
                    ticket_ref=str(dup_row["ticket_ref"] or ""),
                )

            burst_rows = conn.execute(
                """
                SELECT created_epoch FROM feedback_submissions
                WHERE user_id = ? AND created_epoch >= ?
                ORDER BY created_epoch ASC
                """,
                (int(user_id), now_ep - b_win),
            ).fetchall()
            if len(burst_rows) >= b_max:
                oldest = float(burst_rows[0]["created_epoch"])
                wait_s = max(1, int(b_win - (now_ep - oldest)))
                raise RateLimitFeedbackError(
                    f"Feedback rate limit reached ({b_max} submissions per {max(1, b_win // 60)} min). Try again shortly.",
                    retry_after_seconds=wait_s,
                )

            day_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM feedback_submissions WHERE user_id = ? AND created_epoch >= ?",
                (int(user_id), now_ep - 86400),
            ).fetchone()["cnt"]
            if int(day_count) >= d_max:
                raise RateLimitFeedbackError(
                    f"Daily feedback limit reached ({d_max} submissions per 24h).",
                    retry_after_seconds=3600,
                )

            if clean_ip:
                ip_count = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM feedback_submissions WHERE client_ip = ? AND created_epoch >= ?",
                    (clean_ip, now_ep - DEFAULT_IP_WINDOW_SEC),
                ).fetchone()["cnt"]
                if int(ip_count) >= DEFAULT_IP_MAX:
                    raise RateLimitFeedbackError(
                        "Too many feedback submissions from this network. Please try again later.",
                        retry_after_seconds=600,
                    )

            cur = conn.execute(
                """
                INSERT INTO feedback_submissions (
                    ticket_ref, user_id, user_email, category, title, description,
                    status, conversation_consent, conversation_id, conversation_title,
                    conversation_excerpt, source, idempotency_key, dedup_hash,
                    client_ip, created_epoch, created_utc, updated_utc
                ) VALUES ('', ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(user_id),
                    _clean_text(user_email, 254).lower(),
                    clean_cat,
                    clean_title,
                    clean_desc,
                    consent_flag,
                    c_id,
                    c_title,
                    c_excerpt,
                    clean_source,
                    clean_idem,
                    dedup_hash,
                    clean_ip,
                    now_ep,
                    now_iso,
                    now_iso,
                ),
            )
            new_id = int(cur.lastrowid)
            ticket_ref = f"SUG-{new_id:04d}"
            conn.execute(
                "UPDATE feedback_submissions SET ticket_ref = ? WHERE id = ?",
                (ticket_ref, new_id),
            )
            row = conn.execute("SELECT * FROM feedback_submissions WHERE id = ?", (new_id,)).fetchone()
            conn.commit()
            out = self._format_row(row, include_admin=False)
            out["idempotent_replay"] = False
            return out

    def list_user_feedback(self, user_id: int, limit: int = 25) -> list[dict[str, Any]]:
        """List caller's own submissions & current triage status (never other users' or admin notes)."""
        lim = max(1, min(int(limit), 100))
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM feedback_submissions WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (int(user_id), lim),
            ).fetchall()
            return [self._format_row(r, include_admin=False) for r in rows]

    def list_admin_feedback(
        self,
        *,
        status: str = "",
        category: str = "",
        query: str = "",
        limit: int = 200,
    ) -> dict[str, Any]:
        """Centralized owner/admin inbox listing + per-status counts."""
        lim = max(1, min(int(limit), 500))
        clauses: list[str] = []
        args: list[Any] = []
        clean_status = str(status or "").strip().lower()
        clean_cat = str(category or "").strip().lower()
        clean_q = str(query or "").strip().lower()

        if clean_status and clean_status != "all":
            clauses.append("status = ?")
            args.append(clean_status)
        if clean_cat and clean_cat != "all":
            clauses.append("category = ?")
            args.append(clean_cat)
        if clean_q:
            like = f"%{clean_q}%"
            clauses.append("(LOWER(ticket_ref) LIKE ? OR LOWER(title) LIKE ? OR LOWER(description) LIKE ? OR LOWER(user_email) LIKE ?)")
            args.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._tx() as conn:
            rows = conn.execute(
                f"SELECT * FROM feedback_submissions {where_sql} ORDER BY id DESC LIMIT ?",
                (*args, lim),
            ).fetchall()
            count_rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM feedback_submissions GROUP BY status"
            ).fetchall()
            counts = {k: 0 for k in VALID_STATUSES}
            for cr in count_rows:
                counts[str(cr["status"])] = int(cr["cnt"])
            total = sum(counts.values())
            return {
                "items": [self._format_row(r, include_admin=True) for r in rows],
                "counts_by_status": counts,
                "total": total,
            }

    def update_admin_feedback(
        self,
        feedback_id: int,
        *,
        status: str | None = None,
        admin_note: str | None = None,
        reviewer_email: str = "",
    ) -> dict[str, Any]:
        """Admin-only triage status + internal note update."""
        now_iso = _utc_now_iso()
        with self._tx() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM feedback_submissions WHERE id = ?", (int(feedback_id),)).fetchone()
            if row is None:
                raise KeyError(f"Feedback item not found: {feedback_id}")
            new_status = str(status or row["status"]).strip().lower()
            if new_status not in VALID_STATUSES:
                raise FeedbackValidationError(f"Invalid feedback status: {new_status}")
            new_note = _clean_text(admin_note, 2000) if admin_note is not None else row["admin_note"]
            conn.execute(
                """
                UPDATE feedback_submissions
                SET status = ?, admin_note = ?, reviewed_by_email = ?, updated_utc = ?
                WHERE id = ?
                """,
                (new_status, new_note, _clean_text(reviewer_email, 254).lower(), now_iso, int(feedback_id)),
            )
            updated = conn.execute("SELECT * FROM feedback_submissions WHERE id = ?", (int(feedback_id),)).fetchone()
            conn.commit()
            return self._format_row(updated, include_admin=True)
