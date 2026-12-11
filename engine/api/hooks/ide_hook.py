"""
engine/api/hooks/ide_hook.py — Owner-Only Antigravity IDE (`agy`) Mobile Bridge
=================================================================================
Exposes strictly owner/admin read-only conversation telemetry and documented
`agy` CLI execution (`agy -p ... --output-format json [--resume <id>]`).

Security boundaries:
  - Must ONLY be called behind `require_admin_auth` (owner/admin login or admin
    token). Customer session cookies and `scope='chat'` API keys are NEVER allowed.
  - Uses strictly documented paths:
      * `<ANTIGRAVITY_APP_DATA_DIR>/brain/<id>/.system_generated/logs/transcript.jsonl`
      * `/home/google/.gemini/bin/agy` documented CLI subcommands (`remote-control status`, `conversations list`, `-p`)
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
IDE_DB_PATH = Path(os.environ.get("SYMON_IDE_DB", str(API_DATA_DIR / "symon_ide_jobs.sqlite3")))
DEFAULT_APP_DATA_DIR = Path(os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "/home/google/.gemini/antigravity"))
DEFAULT_CLI_APP_DATA_DIR = Path(
    os.environ.get("ANTIGRAVITY_CLI_APP_DATA_DIR", "/home/google/.gemini/antigravity-cli")
)
AGY_BIN = os.environ.get("ANTIGRAVITY_AGENTAPI_EXE", "/home/google/.gemini/bin/agy")
REPO_ROOT = Path(__file__).resolve().parents[3]
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENTS_PER_JOB = 6
_ATT_ID_RE = re.compile(r"^att_[0-9a-f]{12}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class IdeWorkspaceLockedError(RuntimeError):
    """Raised when a second IDE bridge dispatch is attempted while another agent holds the workspace."""


class IdeBridgeHook:
    """SQLite-backed bridge connecting SymonControl mobile/TV clients to local Antigravity sessions."""

    def __init__(
        self,
        db_path: Path | None = None,
        app_data_dir: Path | None = None,
        cli_app_data_dir: Path | None = None,
    ) -> None:
        self.db_path = db_path or IDE_DB_PATH
        self.app_data_dir = app_data_dir or DEFAULT_APP_DATA_DIR
        if cli_app_data_dir is not None:
            self.cli_app_data_dir = cli_app_data_dir
        elif app_data_dir is not None:
            self.cli_app_data_dir = app_data_dir.parent / "antigravity-cli"
        else:
            self.cli_app_data_dir = DEFAULT_CLI_APP_DATA_DIR
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.attachments_dir = self.db_path.parent / "ide_attachments"
        self.attachments_dir.mkdir(parents=True, exist_ok=True)
        self.lock_file_path = self.db_path.with_suffix(".lock")
        self.handoff_log_path = self.db_path.parent / "symon_handoff_log.jsonl"
        self._dispatch_lock = threading.Lock()
        self._active_job_id: str | None = None
        self._init_db()

    def _brain_roots(self) -> list[tuple[str, Path]]:
        roots: list[tuple[str, Path]] = []
        seen: set[Path] = set()
        for source, base in (("CLI", self.cli_app_data_dir), ("IDE", self.app_data_dir)):
            root = base / "brain"
            if root not in seen and root.is_dir():
                seen.add(root)
                roots.append((source, root))
        return roots

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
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
                CREATE TABLE IF NOT EXISTS ide_jobs (
                    id TEXT PRIMARY KEY,
                    prompt TEXT NOT NULL,
                    requested_conversation_id TEXT DEFAULT '',
                    conversation_id TEXT DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'accept-edits',
                    status TEXT NOT NULL DEFAULT 'queued',
                    response_text TEXT DEFAULT '',
                    error_text TEXT DEFAULT '',
                    duration_seconds REAL DEFAULT 0,
                    requested_by TEXT DEFAULT '',
                    attachments_json TEXT DEFAULT '[]',
                    created_utc TEXT NOT NULL,
                    finished_utc TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_ide_jobs_created
                    ON ide_jobs(created_utc DESC);

                CREATE TABLE IF NOT EXISTS ide_attachments (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    rel_path TEXT NOT NULL,
                    abs_path TEXT NOT NULL,
                    uploaded_by TEXT DEFAULT '',
                    created_utc TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_ide_attachments_created
                    ON ide_attachments(created_utc DESC);
                """
            )
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(ide_jobs)").fetchall()}
            if "attachments_json" not in cols:
                conn.execute("ALTER TABLE ide_jobs ADD COLUMN attachments_json TEXT DEFAULT '[]'")
            # Any job left 'running'/'queued' when a previous API process exited is no longer alive.
            conn.execute(
                """
                UPDATE ide_jobs
                SET status = 'interrupted',
                    error_text = CASE WHEN error_text = '' THEN 'API process restarted before job completed.' ELSE error_text END,
                    finished_utc = ?
                WHERE status IN ('running', 'queued')
                """,
                (_utc_now(),),
            )
            conn.commit()

    def remote_control_status(self) -> dict[str, Any]:
        """Query documented `agy remote-control status` output safely."""
        if not Path(AGY_BIN).is_file():
            return {"active": False, "detail": "agy binary not installed", "url": "https://antigravity.google.com"}
        try:
            res = subprocess.run(
                [AGY_BIN, "remote-control", "status"],
                capture_output=True,
                text=True,
                timeout=6,
            )
            out = (res.stdout or "") + (res.stderr or "")
            active = "active" in out.lower()
            instance = ""
            for line in out.splitlines():
                if "Instance name:" in line:
                    instance = line.split("Instance name:", 1)[1].split("(")[0].strip()
            return {
                "active": active,
                "instance": instance,
                "url": "https://antigravity.google.com",
                "raw": out.strip()[:400],
            }
        except Exception as exc:
            return {"active": False, "detail": str(exc), "url": "https://antigravity.google.com"}

    @staticmethod
    def _is_subagent_transcript(tr_path: Path) -> bool:
        """Return True when a transcript was spawned as an internal subagent child (source == SYSTEM)."""
        try:
            with tr_path.open("r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    stripped = raw_line.strip()
                    if not stripped:
                        continue
                    obj = json.loads(stripped)
                    return str(obj.get("source") or "").upper() == "SYSTEM"
        except Exception:
            return False
        return False

    def _append_handoff_event(self, payload: dict[str, Any]) -> None:
        """Append a single mutual-awareness handoff record shared across mobile, CLI, and GUI."""
        try:
            line = json.dumps({"ts": _utc_now(), **payload}, ensure_ascii=True)
            with self.handoff_log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    def workspace_lock_status(self) -> dict[str, Any]:
        """Report whether any headless IDE bridge job currently holds the workstation lock."""
        with self._tx() as conn:
            row = conn.execute(
                """
                SELECT id, prompt, requested_conversation_id, conversation_id, mode, requested_by, created_utc
                FROM ide_jobs
                WHERE status IN ('running', 'queued')
                ORDER BY created_utc DESC
                LIMIT 1
                """
            ).fetchone()
        if row:
            rec = dict(row)
            return {
                "locked": True,
                "active_job_id": rec["id"],
                "mode": rec["mode"],
                "conversation_id": rec["conversation_id"] or rec["requested_conversation_id"],
                "requested_by": rec["requested_by"],
                "started_utc": rec["created_utc"],
            }
        return {
            "locked": bool(self._active_job_id),
            "active_job_id": self._active_job_id or "",
            "mode": "",
            "conversation_id": "",
            "requested_by": "",
            "started_utc": "",
        }

    def list_brain_conversations(self, limit: int = 12) -> list[dict[str, Any]]:
        """List top-level brain conversation directories (main CLI + GUI IDE), filtering out subagents."""
        by_id: dict[str, tuple[float, dict[str, Any]]] = {}
        for source, brain_root in self._brain_roots():
            for child in brain_root.iterdir():
                if not child.is_dir() or child.name in ("tempmediaStorage",):
                    continue
                tr_path = child / ".system_generated" / "logs" / "transcript.jsonl"
                if not tr_path.is_file():
                    continue
                if source == "CLI" and self._is_subagent_transcript(tr_path):
                    continue
                stat = tr_path.stat()
                preview = ""
                try:
                    with tr_path.open("rb") as fh:
                        fh.seek(max(0, stat.st_size - 8192))
                        tail = fh.read().decode("utf-8", errors="replace").splitlines()
                    for line in reversed(tail):
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        txt = str(obj.get("content") or obj.get("text") or "").strip()
                        if txt and obj.get("type") in ("USER_REQUEST", "PLANNER_RESPONSE", "RESPONSE", "USER"):
                            tag = "CLI" if source == "CLI" else "IDE-GUI"
                            preview = f"[{tag}] {txt[:132]}"
                            break
                except Exception:
                    pass
                tag = "CLI" if source == "CLI" else "IDE-GUI"
                prev_entry = by_id.get(child.name)
                if prev_entry is None or stat.st_mtime > prev_entry[0]:
                    by_id[child.name] = (
                        stat.st_mtime,
                        {
                            "id": child.name,
                            "source": source.lower(),
                            "resumable": source == "CLI",
                            "updated_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                            "transcript_bytes": int(stat.st_size),
                            "preview": preview or f"[{tag}] {child.name[:8]}",
                        },
                    )
        entries = sorted(by_id.values(), key=lambda pair: pair[0], reverse=True)
        return [item for _, item in entries[: max(1, min(limit, 50))]]

    def _find_transcript_path(self, cid: str) -> Path | None:
        for _, brain_root in self._brain_roots():
            candidate = brain_root / cid / ".system_generated" / "logs" / "transcript.jsonl"
            if candidate.is_file():
                return candidate
        return None

    def read_transcript(self, conversation_id: str, limit: int = 30) -> list[dict[str, Any]]:
        """Read tail messages cleanly from documented `transcript.jsonl` (safe UUID validation)."""
        cid = (conversation_id or "").strip()
        if not cid or "/" in cid or ".." in cid:
            raise ValueError("Invalid conversation ID.")
        tr_path = self._find_transcript_path(cid)
        if tr_path is None:
            return []
        lim = max(1, min(int(limit), 80))
        items: list[dict[str, Any]] = []
        try:
            with tr_path.open("r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()[-250:]
        except OSError:
            return []
        for raw in lines:
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            typ = str(obj.get("type") or "")
            src = str(obj.get("source") or "")
            txt = ""
            if typ in ("USER_REQUEST", "USER"):
                txt = str(obj.get("content") or obj.get("text") or "").strip()
                role = "user"
            elif typ == "PLANNER_RESPONSE" and obj.get("status") == "DONE":
                txt = str(obj.get("content") or obj.get("response") or obj.get("text") or "").strip()
                role = "assistant"
            elif src == "USER":
                txt = str(obj.get("content") or obj.get("text") or "").strip()
                role = "user"
            else:
                continue
            if not txt:
                continue
            items.append(
                {
                    "step_index": obj.get("step_index"),
                    "role": role,
                    "type": typ,
                    "text": txt[:2000],
                    "created_at": str(obj.get("created_at") or ""),
                }
            )
        return items[-lim:]

    @staticmethod
    def _hydrate_job(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        raw_att = d.get("attachments_json") or "[]"
        try:
            atts = json.loads(raw_att) if isinstance(raw_att, str) else []
        except Exception:
            atts = []
        d["attachments"] = atts if isinstance(atts, list) else []
        return d

    def save_attachment(
        self,
        *,
        filename: str,
        raw_bytes: bytes,
        mime_type: str = "",
        uploaded_by: str = "owner",
    ) -> dict[str, Any]:
        """Persist an uploaded file safely inside `ide_attachments/` for `agy` workspace access."""
        if not raw_bytes:
            raise ValueError("Attachment payload is empty.")
        if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f"Attachment exceeds {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MiB limit.")

        raw_name = Path((filename or "attachment.bin").replace("\\", "/")).name
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._")[:100] or "attachment.bin"
        guessed_mime, _ = mimetypes.guess_type(safe_name)
        clean_mime = (mime_type or "").split(";", 1)[0].strip().lower()[:128]
        if not clean_mime or clean_mime == "application/octet-stream":
            clean_mime = guessed_mime or clean_mime or "application/octet-stream"

        att_id = f"att_{uuid.uuid4().hex[:12]}"
        dest = (self.attachments_dir / f"{att_id}_{safe_name}").resolve()
        root_resolved = self.attachments_dir.resolve()
        if not dest.is_relative_to(root_resolved):
            raise ValueError("Invalid attachment filename.")

        dest.write_bytes(raw_bytes)
        digest = hashlib.sha256(raw_bytes).hexdigest()
        now = _utc_now()
        try:
            rel_path = str(dest.relative_to(REPO_ROOT))
        except ValueError:
            rel_path = dest.name

        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO ide_attachments
                    (id, filename, mime_type, size_bytes, sha256, rel_path, abs_path, uploaded_by, created_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (att_id, safe_name, clean_mime, len(raw_bytes), digest, rel_path, str(dest), uploaded_by, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM ide_attachments WHERE id = ?", (att_id,)).fetchone()
            return dict(row)

    def list_attachments(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return most recent uploaded IDE bridge attachments."""
        lim = max(1, min(int(limit), 50))
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM ide_attachments ORDER BY created_utc DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_attachment(self, att_id: str) -> dict[str, Any] | None:
        """Fetch an attachment metadata record by ID if present on disk."""
        clean_id = (att_id or "").strip()
        if not _ATT_ID_RE.match(clean_id):
            return None
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM ide_attachments WHERE id = ?", (clean_id,)).fetchone()
            if not row:
                return None
            rec = dict(row)
            if not Path(rec["abs_path"]).is_file():
                return None
            return rec

    def delete_attachment(self, att_id: str) -> bool:
        """Delete an uploaded IDE bridge attachment from disk and SQLite."""
        clean_id = (att_id or "").strip()
        if not _ATT_ID_RE.match(clean_id):
            return False
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM ide_attachments WHERE id = ?", (clean_id,)).fetchone()
            if not row:
                return False
            path = Path(row["abs_path"]).resolve()
            root_resolved = self.attachments_dir.resolve()
            if path.is_relative_to(root_resolved) and path.is_file():
                path.unlink(missing_ok=True)
            cur = conn.execute("DELETE FROM ide_attachments WHERE id = ?", (clean_id,))
            conn.commit()
            return cur.rowcount > 0

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return the most recent dispatched `agy` bridge jobs ordered newest first."""
        lim = max(1, min(int(limit), 50))
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM ide_jobs ORDER BY created_utc DESC LIMIT ?", (lim,)).fetchall()
            return [self._hydrate_job(r) for r in rows if r is not None]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Fetch a single `ide_jobs` record by job ID, or None if missing."""
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM ide_jobs WHERE id = ?", (job_id.strip(),)).fetchone()
            return self._hydrate_job(row)

    @staticmethod
    def _build_agent_prompt(prompt: str, attachments: list[dict[str, Any]]) -> str:
        if not attachments:
            return prompt
        lines = ["[SymonControl Attachments uploaded into workspace (inspect directly via read_file):]"]
        for att in attachments:
            lines.append(
                f"- {att['filename']} ({att['mime_type']}, {att['size_bytes']} bytes): {att['abs_path']}"
            )
        lines.append("")
        lines.append(prompt)
        return "\n".join(lines)

    def dispatch_prompt(
        self,
        *,
        prompt: str = "",
        conversation_id: str = "",
        mode: str = "accept-edits",
        requested_by: str = "owner",
        attachment_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Dispatch a prompt and optional uploaded attachments to documented `agy -p`."""
        resolved_atts: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for raw_id in (attachment_ids or []):
            cid = str(raw_id or "").strip()
            if not cid or cid in seen_ids:
                continue
            if len(resolved_atts) >= MAX_ATTACHMENTS_PER_JOB:
                raise ValueError(f"At most {MAX_ATTACHMENTS_PER_JOB} attachments may be attached per dispatch.")
            att = self.get_attachment(cid)
            if not att:
                raise ValueError(f"Attachment not found: {cid}")
            seen_ids.add(cid)
            resolved_atts.append(
                {
                    "id": att["id"],
                    "filename": att["filename"],
                    "mime_type": att["mime_type"],
                    "size_bytes": att["size_bytes"],
                    "rel_path": att["rel_path"],
                    "abs_path": att["abs_path"],
                    "created_utc": att["created_utc"],
                }
            )

        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            if resolved_atts:
                clean_prompt = "Inspect the attached file(s)."
            else:
                raise ValueError("Prompt cannot be empty.")
        if len(clean_prompt) > 4000:
            raise ValueError("Prompt exceeds 4,000 characters.")
        clean_mode = mode if mode in ("plan", "accept-edits", "auto") else "auto"
        req_conv = (conversation_id or "").strip()
        if req_conv and ("/" in req_conv or ".." in req_conv):
            raise ValueError("Invalid conversation ID.")
        if req_conv:
            tr = self._find_transcript_path(req_conv)
            if tr is not None and self._is_subagent_transcript(tr):
                raise ValueError(
                    "Selected conversation is an internal read-only subagent; choose the main [CLI] or [IDE-GUI] session."
                )

        agent_prompt = self._build_agent_prompt(clean_prompt, resolved_atts)
        job_id = f"ide_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._dispatch_lock:
            lock_state = self.workspace_lock_status()
            if lock_state.get("locked"):
                raise IdeWorkspaceLockedError(
                    f"Workstation busy: active IDE job {lock_state.get('active_job_id')} "
                    f"({lock_state.get('mode') or 'running'}) started at {lock_state.get('started_utc') or 'now'}. "
                    "Only one agent runs on /home/google/SymonStack at a time."
                )
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO ide_jobs
                        (id, prompt, requested_conversation_id, conversation_id, mode, status, requested_by, attachments_json, created_utc)
                    VALUES (?, ?, ?, '', ?, 'running', ?, ?, ?)
                    """,
                    (job_id, clean_prompt, req_conv, clean_mode, requested_by, json.dumps(resolved_atts), now),
                )
                conn.commit()
            self._active_job_id = job_id

        self._append_handoff_event(
            {
                "event": "dispatch_started",
                "job_id": job_id,
                "mode": clean_mode,
                "requested_conversation_id": req_conv,
                "requested_by": requested_by,
                "attachment_count": len(resolved_atts),
                "prompt": clean_prompt[:200],
            }
        )
        t = threading.Thread(
            target=self._run_agy_job,
            args=(job_id, agent_prompt, req_conv, clean_mode),
            daemon=True,
        )
        t.start()
        return self.get_job(job_id) or {"id": job_id, "status": "running", "attachments": resolved_atts}

    def _run_agy_subprocess(self, cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )

    def _build_handover_prompt(self, prompt: str, conv_id: str) -> str:
        """Carry recent read-only IDE transcript lines when spawning a CLI thread from a GUI session."""
        snippet_lines: list[str] = []
        for msg in self.read_transcript(conv_id, limit=6):
            snippet_lines.append(f"{msg.get('role', 'user').upper()}: {str(msg.get('text') or '')[:350]}")
        context_block = "\n".join(snippet_lines) if snippet_lines else "(no transcript snippet available)"
        return (
            f"[Mobile IDE handover from workstation session {conv_id} in /home/google/SymonStack]\n"
            f"Recent context:\n{context_block}\n\n"
            f"User request:\n{prompt}"
        )

    @staticmethod
    def _is_trajectory_not_found(res: subprocess.CompletedProcess[str]) -> bool:
        combined = ((res.stdout or "") + "\n" + (res.stderr or "")).lower()
        return "trajectory not found" in combined

    def _run_agy_job(self, job_id: str, prompt: str, conv_id: str, mode: str) -> None:
        base_cmd = [AGY_BIN, "-p", prompt, "--output-format", "json", "--mode", mode]
        cmd = [*base_cmd, "--conversation", conv_id] if conv_id else base_cmd

        status = "failed"
        resolved_conv = conv_id
        response_text = ""
        error_text = ""
        duration = 0.0
        lock_fh = None
        try:
            try:
                lock_fh = self.lock_file_path.open("a+", encoding="utf-8")
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as lock_exc:
                raise IdeWorkspaceLockedError(f"Another process holds {self.lock_file_path.name}: {lock_exc}") from lock_exc

            env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("ANTIGRAVITY_LS_ADDRESS", "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_CONVERSATION_ID")
            }
            res = self._run_agy_subprocess(cmd, env)
            if conv_id and res.returncode != 0 and self._is_trajectory_not_found(res):
                # GUI-only IDE sessions live in ~/.gemini/antigravity and cannot be resumed by CLI;
                # roll over seamlessly into a resumable CLI thread with recent context attached.
                handover_prompt = self._build_handover_prompt(prompt, conv_id)
                res = self._run_agy_subprocess(
                    [AGY_BIN, "-p", handover_prompt, "--output-format", "json", "--mode", mode],
                    env,
                )
            raw_out = (res.stdout or "").strip()
            if res.returncode == 0 and raw_out:
                try:
                    data = json.loads(raw_out.splitlines()[-1])
                    resolved_conv = str(data.get("conversation_id") or conv_id)
                    response_text = str(data.get("response") or "").strip()
                    duration = float(data.get("duration_seconds") or 0.0)
                    denied = [d for d in (data.get("denied_actions") or []) if isinstance(d, dict)]
                    agy_status = str(data.get("status") or "SUCCESS").upper()
                    if denied:
                        names = ", ".join(
                            str(d.get("display_name") or d.get("action") or "action") for d in denied
                        )
                        status = "blocked_permissions"
                        error_text = (
                            f"Blocked permissions ({names}) under mode '{mode}'. "
                            "Switch Agent Mode to 'auto' for edits + shell commands."
                        )
                        if not response_text:
                            response_text = raw_out
                    elif agy_status != "SUCCESS":
                        status = "failed"
                        error_text = str(data.get("error") or f"Agent status={agy_status}")[:2000]
                        if not response_text:
                            response_text = raw_out
                    else:
                        status = "completed"
                        if not response_text:
                            response_text = raw_out
                except json.JSONDecodeError:
                    status = "completed"
                    response_text = raw_out
            else:
                error_text = ((res.stderr or "") + "\n" + raw_out).strip()[:2000] or f"Exit code {res.returncode}"
        except Exception as exc:
            error_text = str(exc)[:2000]
        finally:
            if lock_fh is not None:
                try:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    lock_fh.close()
                except OSError:
                    pass
            with self._dispatch_lock:
                if self._active_job_id == job_id:
                    self._active_job_id = None

        with self._tx() as conn:
            conn.execute(
                """
                UPDATE ide_jobs
                SET status = ?, conversation_id = ?, response_text = ?, error_text = ?, duration_seconds = ?, finished_utc = ?
                WHERE id = ?
                """,
                (status, resolved_conv, response_text[:12000], error_text, duration, _utc_now(), job_id),
            )
            conn.commit()
        self._append_handoff_event(
            {
                "event": "dispatch_finished",
                "job_id": job_id,
                "status": status,
                "conversation_id": resolved_conv,
                "error_text": error_text[:200],
            }
        )
