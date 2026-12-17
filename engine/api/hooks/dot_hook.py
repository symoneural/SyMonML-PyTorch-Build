"""
engine/api/hooks/dot_hook.py — Symon Dot ("Meet Your Dot") Persistent Agent Hook
====================================================================================
Always-on personal local companion backed by SymonStack SQLite state + CPU inference.

Safety & billing guarantees:
  - Proactive scheduled ticks ONLY run read-only checks (local math, allowlisted
    status reads, or SSRF-safe public HTTPS checks) and record crisp notes in
    `dot_notes`.
  - Any requested mutation or external action queues cleanly into `dot_approvals`
    (`status='pending'`) for explicit human Approve / Deny.
  - Strictly enforces customer_chat_enabled AND positive token balance (never runs
    free unbilled inference; pauses cleanly at 0 tokens with `paused_zero_tokens`).
"""

from __future__ import annotations

import ipaddress
import os
import socket
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DOT_DB_PATH = Path(os.environ.get("SYMON_DOT_DB", str(API_DATA_DIR / "symon_dots.sqlite3")))

DOT_COLORS = ("emerald", "ocean", "amber", "violet", "silver")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _is_safe_public_url(raw_url: str) -> tuple[bool, str]:
    """Allow strictly public http/https URLs; block loopback, RFC1918, link-local, metadata IPs."""
    url = (raw_url or "").strip()
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False, "Invalid URL syntax."
    if parsed.scheme not in ("http", "https"):
        return False, "Only http:// and https:// URLs are permitted."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return False, "Localhost and .local hostnames are blocked."
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        return False, f"DNS resolution failed: {exc}"
    for info in infos:
        addr_str = info[4][0].split("%")[0]
        try:
            ip = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False, f"Blocked non-public address ({addr_str})."
    return True, url


class DotHook:
    """SQLite-backed persistent companion store and read-only tick scheduler for Symon Dot."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DOT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._tick_lock = threading.Lock()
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
                CREATE TABLE IF NOT EXISTS symon_dots (
                    user_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL DEFAULT 'Symon Dot',
                    color TEXT NOT NULL DEFAULT 'emerald',
                    persona TEXT NOT NULL DEFAULT 'Concise, technical, proactive observer.',
                    autonomy_mode TEXT NOT NULL DEFAULT 'read_only_proactive',
                    proactive_enabled INTEGER NOT NULL DEFAULT 1,
                    interval_minutes INTEGER NOT NULL DEFAULT 30,
                    last_tick_utc TEXT DEFAULT '',
                    updated_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dot_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    instructions TEXT NOT NULL,
                    target_url TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    cadence_minutes INTEGER NOT NULL DEFAULT 60,
                    last_run_utc TEXT DEFAULT '',
                    next_run_utc TEXT NOT NULL,
                    created_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dot_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    task_id INTEGER,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'brief',
                    tokens_used INTEGER NOT NULL DEFAULT 0,
                    created_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS dot_approvals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    task_id INTEGER,
                    action_summary TEXT NOT NULL,
                    action_payload TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_utc TEXT NOT NULL,
                    decided_utc TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS dot_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    task_id INTEGER,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    tokens_used INTEGER NOT NULL DEFAULT 0,
                    created_utc TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_dot_tasks_user ON dot_tasks(user_id, status);
                CREATE INDEX IF NOT EXISTS idx_dot_notes_user ON dot_notes(user_id, id DESC);
                CREATE INDEX IF NOT EXISTS idx_dot_approvals_user ON dot_approvals(user_id, status, id DESC);
                CREATE INDEX IF NOT EXISTS idx_dot_runs_user ON dot_runs(user_id, id DESC);
                """
            )
            conn.commit()

    def get_or_create_dot(self, user_id: int) -> dict[str, Any]:
        """Fetch the user's Symon Dot profile, lazily creating default settings on first access."""
        now = _utc_now().isoformat()
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM symon_dots WHERE user_id = ?", (int(user_id),)).fetchone()
            if not row:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO symon_dots
                        (user_id, name, color, persona, autonomy_mode, proactive_enabled, interval_minutes, last_tick_utc, updated_utc)
                    VALUES (?, 'Symon Dot', 'emerald', 'Concise, practical, local-first compute assistant.', 'read_only_proactive', 1, 30, '', ?)
                    """,
                    (int(user_id), now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM symon_dots WHERE user_id = ?", (int(user_id),)).fetchone()
            d = dict(row)
            d["proactive_enabled"] = bool(d["proactive_enabled"])
            return d

    def update_dot(
        self,
        user_id: int,
        *,
        name: str | None = None,
        color: str | None = None,
        persona: str | None = None,
        proactive_enabled: bool | None = None,
        interval_minutes: int | None = None,
    ) -> dict[str, Any]:
        """Update bounded persona, color, cadence, and proactive toggle settings for a user's Dot."""
        cur = self.get_or_create_dot(user_id)
        new_name = (name if name is not None else cur["name"]).strip()[:60] or "Symon Dot"
        new_color = (color if color is not None else cur["color"]).strip().lower()
        if new_color not in DOT_COLORS:
            new_color = "emerald"
        new_persona = (persona if persona is not None else cur["persona"]).strip()[:500] or cur["persona"]
        new_proactive = bool(cur["proactive_enabled"] if proactive_enabled is None else proactive_enabled)
        new_interval = max(5, min(int(interval_minutes if interval_minutes is not None else cur["interval_minutes"]), 1440))
        now = _utc_now().isoformat()
        with self._tx() as conn:
            conn.execute(
                """
                UPDATE symon_dots
                SET name = ?, color = ?, persona = ?, proactive_enabled = ?, interval_minutes = ?, updated_utc = ?
                WHERE user_id = ?
                """,
                (new_name, new_color, new_persona, int(new_proactive), new_interval, now, int(user_id)),
            )
            conn.commit()
        return self.get_or_create_dot(user_id)

    def create_task(
        self,
        user_id: int,
        *,
        title: str,
        instructions: str,
        target_url: str = "",
        cadence_minutes: int = 60,
    ) -> dict[str, Any]:
        """Create a recurring read-only Dot monitor task after validating public target_url safety."""
        self.get_or_create_dot(user_id)
        clean_title = (title or "").strip()[:120]
        clean_inst = (instructions or "").strip()[:1200]
        if not clean_title or not clean_inst:
            raise ValueError("Task title and instructions are required.")
        clean_url = (target_url or "").strip()[:300]
        if clean_url:
            ok, reason = _is_safe_public_url(clean_url)
            if not ok:
                raise ValueError(f"Rejected target_url: {reason}")
        cadence = max(5, min(int(cadence_minutes), 1440))
        now_dt = _utc_now()
        now = now_dt.isoformat()
        next_run = (now_dt + timedelta(minutes=cadence)).isoformat()
        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO dot_tasks
                    (user_id, title, instructions, target_url, status, cadence_minutes, last_run_utc, next_run_utc, created_utc)
                VALUES (?, ?, ?, ?, 'active', ?, '', ?, ?)
                """,
                (int(user_id), clean_title, clean_inst, clean_url, cadence, next_run, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM dot_tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def set_task_status(self, user_id: int, task_id: int, status: str) -> dict[str, Any]:
        """Transition an owned Dot task between `active`, `paused`, and `done`."""
        clean_status = status.strip().lower()
        if clean_status not in ("active", "paused", "done"):
            raise ValueError("Task status must be active, paused, or done.")
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE dot_tasks SET status = ? WHERE id = ? AND user_id = ?",
                (clean_status, int(task_id), int(user_id)),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Task {task_id} not found.")
            conn.commit()
            row = conn.execute("SELECT * FROM dot_tasks WHERE id = ?", (int(task_id),)).fetchone()
            return dict(row)

    def delete_task(self, user_id: int, task_id: int) -> bool:
        """Delete an owned Dot task by ID, returning True if a row was removed."""
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM dot_tasks WHERE id = ? AND user_id = ?", (int(task_id), int(user_id)))
            conn.commit()
            return cur.rowcount > 0

    def queue_approval(
        self,
        user_id: int,
        *,
        action_summary: str,
        action_payload: str = "",
        task_id: int | None = None,
    ) -> dict[str, Any]:
        """Enqueue a proposed write/external action into `dot_approvals` for explicit user approval."""
        now = _utc_now().isoformat()
        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO dot_approvals (user_id, task_id, action_summary, action_payload, status, created_utc, decided_utc)
                VALUES (?, ?, ?, ?, 'pending', ?, '')
                """,
                (int(user_id), task_id, action_summary.strip()[:240], action_payload.strip()[:1000], now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM dot_approvals WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def decide_approval(self, user_id: int, approval_id: int, decision: str) -> dict[str, Any]:
        """Record an `approve` or `deny` decision on a pending approval and append an audit note."""
        clean = decision.strip().lower()
        if clean not in ("approve", "approved", "deny", "denied"):
            raise ValueError("Decision must be approve or deny.")
        new_status = "approved" if clean.startswith("approve") else "denied"
        now = _utc_now().isoformat()
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM dot_approvals WHERE id = ? AND user_id = ?",
                (int(approval_id), int(user_id)),
            ).fetchone()
            if not row:
                raise KeyError(f"Approval {approval_id} not found.")
            conn.execute(
                "UPDATE dot_approvals SET status = ?, decided_utc = ? WHERE id = ? AND user_id = ?",
                (new_status, now, int(approval_id), int(user_id)),
            )
            conn.execute(
                """
                INSERT INTO dot_notes (user_id, task_id, title, content, kind, tokens_used, created_utc)
                VALUES (?, ?, ?, ?, 'memory', 0, ?)
                """,
                (
                    int(user_id),
                    row["task_id"],
                    f"Approval {new_status}: {row['action_summary'][:80]}",
                    f"Owner/user marked action '{row['action_summary']}' as {new_status} at {now}.",
                    now,
                ),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM dot_approvals WHERE id = ?", (int(approval_id),)).fetchone()
            return dict(updated)

    def get_snapshot(self, user_id: int) -> dict[str, Any]:
        """Return the user's current Dot configuration, recent tasks, notes, approvals, and runs."""
        dot = self.get_or_create_dot(user_id)
        with self._tx() as conn:
            tasks = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM dot_tasks WHERE user_id = ? ORDER BY id DESC LIMIT 30", (int(user_id),)
                ).fetchall()
            ]
            notes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM dot_notes WHERE user_id = ? ORDER BY id DESC LIMIT 25", (int(user_id),)
                ).fetchall()
            ]
            approvals = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM dot_approvals WHERE user_id = ? ORDER BY id DESC LIMIT 25", (int(user_id),)
                ).fetchall()
            ]
            runs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM dot_runs WHERE user_id = ? ORDER BY id DESC LIMIT 20", (int(user_id),)
                ).fetchall()
            ]
        return {
            "dot": dot,
            "tasks": tasks,
            "notes": notes,
            "approvals": approvals,
            "runs": runs,
        }

    def due_user_ids(self, limit: int = 10) -> list[int]:
        """Return user IDs that have proactive Dots enabled and at least one due active task."""
        now = _utc_now().isoformat()
        with self._tx() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT t.user_id
                FROM dot_tasks t
                JOIN symon_dots d ON d.user_id = t.user_id
                WHERE t.status = 'active'
                  AND d.proactive_enabled = 1
                  AND t.next_run_utc <= ?
                LIMIT ?
                """,
                (now, int(limit)),
            ).fetchall()
            return [int(r["user_id"]) for r in rows]

    @staticmethod
    def _probe_public_url(url: str) -> str:
        ok, reason = _is_safe_public_url(url)
        if not ok:
            return f"URL check blocked ({reason})"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SymonDot/1.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                snippet = resp.read(1200).decode("utf-8", errors="replace").strip()
                return f"HTTP {resp.status} ({len(snippet)} chars preview): {snippet[:350]}"
        except Exception as exc:
            return f"HTTP probe failed: {exc}"

    def run_tick(
        self,
        *,
        user_id: int,
        email: str,
        role: str,
        billing_hook: Any,
        customer_chat_enabled_fn: Callable[[], bool],
        infer_fn: Callable[[list[dict[str, str]], int], dict[str, Any]],
        task_id: int | None = None,
        manual_prompt: str = "",
    ) -> dict[str, Any]:
        """Run one safe read-only Symon Dot step and atomically deduct tokens."""
        dot = self.get_or_create_dot(user_id)
        now_dt = _utc_now()
        now = now_dt.isoformat()
        is_admin = role in ("owner", "admin")

        if not is_admin and not customer_chat_enabled_fn():
            self._record_run(user_id, task_id, "paused_chat_off", "Customer chat switch is OFF; paused cleanly.", 0, now)
            return {"ok": False, "status": "paused_chat_off", "detail": "Customer inference is currently paused."}

        if not is_admin:
            bal = int(billing_hook.get_balance(user_id, email))
            if bal <= 0:
                self._record_run(user_id, task_id, "paused_zero_tokens", "Wallet balance reached 0 tokens; paused cleanly.", 0, now)
                return {"ok": False, "status": "paused_zero_tokens", "detail": "Top up tokens to resume Symon Dot."}

        task_row = None
        with self._tx() as conn:
            if task_id is not None:
                task_row = conn.execute(
                    "SELECT * FROM dot_tasks WHERE id = ? AND user_id = ?", (int(task_id), int(user_id))
                ).fetchone()
            elif not manual_prompt.strip():
                task_row = conn.execute(
                    "SELECT * FROM dot_tasks WHERE user_id = ? AND status = 'active' ORDER BY next_run_utc ASC LIMIT 1",
                    (int(user_id),),
                ).fetchone()

        if not task_row and not manual_prompt.strip():
            return {"ok": True, "status": "idle", "detail": "No active Symon Dot task to run yet."}

        title = (task_row["title"] if task_row else "Ad-hoc Dot Check")
        instructions = (task_row["instructions"] if task_row else manual_prompt.strip())
        target_url = (task_row["target_url"] if task_row else "")
        resolved_task_id = int(task_row["id"]) if task_row else None

        evidence_parts: list[str] = []
        if target_url:
            evidence_parts.append(self._probe_public_url(target_url))

        # Check if instructions request an external mutation / email / deploy action -> queue approval!
        lower_inst = instructions.lower()
        needs_approval = any(
            kw in lower_inst
            for kw in ("send email", "post ", "publish", "charge", "refund", "delete", "deploy", "webhook", "purchase")
        )
        approval_created = None
        if needs_approval:
            approval_created = self.queue_approval(
                user_id,
                task_id=resolved_task_id,
                action_summary=f"Review proposed action for '{title}'",
                action_payload=instructions[:500],
            )

        sys_msg = (
            f"You are {dot['name']}, an always-on read-only background assistant for SyMoNeuRaL. "
            f"Persona: {dot['persona']}. "
            "Produce a crisp working note (max 4 concise bullet points). Never claim to have sent external emails or mutations; "
            "if the task asks for external mutations, summarize your prepared draft and note it awaits user approval."
        )
        user_msg = f"Task: {title}\nInstructions: {instructions}"
        if evidence_parts:
            user_msg += "\nObserved read-only check:\n" + "\n".join(evidence_parts)
        if approval_created:
            user_msg += f"\n(An explicit approval request #{approval_created['id']} was queued for the user.)"

        messages = [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": user_msg},
        ]

        res = infer_fn(messages, 220)
        reply = (res.get("content") or "").strip() or "Completed read-only check."
        total_tokens = max(
            1,
            int(res.get("prompt_tokens") or 0) + int(res.get("completion_tokens") or max(1, len(reply) // 4)),
        )

        remaining_tokens: int | None = None
        if not is_admin:
            wallet = billing_hook.deduct_tokens(
                user_id=user_id,
                email=email,
                tokens=total_tokens,
                note=f"symondot:{resolved_task_id or 'manual'}",
            )
            remaining_tokens = int(wallet["balance_tokens"])

        with self._tx() as conn:
            cur = conn.execute(
                """
                INSERT INTO dot_notes (user_id, task_id, title, content, kind, tokens_used, created_utc)
                VALUES (?, ?, ?, ?, 'brief', ?, ?)
                """,
                (int(user_id), resolved_task_id, title, reply, total_tokens, now),
            )
            note_id = int(cur.lastrowid)
            if task_row:
                next_run = (now_dt + timedelta(minutes=int(task_row["cadence_minutes"]))).isoformat()
                conn.execute(
                    "UPDATE dot_tasks SET last_run_utc = ?, next_run_utc = ? WHERE id = ?",
                    (now, next_run, int(task_row["id"])),
                )
            conn.execute("UPDATE symon_dots SET last_tick_utc = ?, updated_utc = ? WHERE user_id = ?", (now, now, int(user_id)))
            conn.commit()
            note = dict(conn.execute("SELECT * FROM dot_notes WHERE id = ?", (note_id,)).fetchone())

        self._record_run(user_id, resolved_task_id, "ok", reply[:220], total_tokens, now)
        return {
            "ok": True,
            "status": "ok",
            "note": note,
            "approval": approval_created,
            "tokens_used": total_tokens,
            "remaining_tokens": remaining_tokens,
        }

    def _record_run(
        self,
        user_id: int,
        task_id: int | None,
        status: str,
        summary: str,
        tokens_used: int,
        created_utc: str,
    ) -> None:
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO dot_runs (user_id, task_id, status, summary, tokens_used, created_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (int(user_id), task_id, status, summary[:400], int(tokens_used), created_utc),
            )
            conn.commit()
