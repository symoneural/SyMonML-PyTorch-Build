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

import json
import os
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


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
                    created_utc TEXT NOT NULL,
                    finished_utc TEXT DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_ide_jobs_created
                    ON ide_jobs(created_utc DESC);
                """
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

    def list_brain_conversations(self, limit: int = 12) -> list[dict[str, Any]]:
        """List active brain conversation directories (GUI IDE + CLI) by newest transcript update."""
        by_id: dict[str, tuple[float, dict[str, Any]]] = {}
        for source, brain_root in self._brain_roots():
            for child in brain_root.iterdir():
                if not child.is_dir() or child.name in ("tempmediaStorage",):
                    continue
                tr_path = child / ".system_generated" / "logs" / "transcript.jsonl"
                if not tr_path.is_file():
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
                            preview = f"[{source}] {txt[:132]}"
                            break
                except Exception:
                    pass
                prev_entry = by_id.get(child.name)
                if prev_entry is None or stat.st_mtime > prev_entry[0]:
                    by_id[child.name] = (
                        stat.st_mtime,
                        {
                            "id": child.name,
                            "source": source.lower(),
                            "updated_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                            "transcript_bytes": int(stat.st_size),
                            "preview": preview or f"[{source}] {child.name[:8]}",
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

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return the most recent dispatched `agy` bridge jobs ordered newest first."""
        lim = max(1, min(int(limit), 50))
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM ide_jobs ORDER BY created_utc DESC LIMIT ?", (lim,)).fetchall()
            return [dict(r) for r in rows]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Fetch a single `ide_jobs` record by job ID, or None if missing."""
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM ide_jobs WHERE id = ?", (job_id.strip(),)).fetchone()
            return dict(row) if row else None

    def dispatch_prompt(
        self,
        *,
        prompt: str,
        conversation_id: str = "",
        mode: str = "accept-edits",
        requested_by: str = "owner",
    ) -> dict[str, Any]:
        """Dispatch a prompt cleanly to documented `/home/google/.gemini/bin/agy -p ... --output-format json`."""
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("Prompt cannot be empty.")
        if len(clean_prompt) > 4000:
            raise ValueError("Prompt exceeds 4,000 characters.")
        clean_mode = mode if mode in ("plan", "accept-edits", "auto") else "accept-edits"
        req_conv = (conversation_id or "").strip()
        if req_conv and ("/" in req_conv or ".." in req_conv):
            raise ValueError("Invalid conversation ID.")

        job_id = f"ide_{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO ide_jobs
                    (id, prompt, requested_conversation_id, conversation_id, mode, status, requested_by, created_utc)
                VALUES (?, ?, ?, '', ?, 'running', ?, ?)
                """,
                (job_id, clean_prompt, req_conv, clean_mode, requested_by, now),
            )
            conn.commit()

        t = threading.Thread(
            target=self._run_agy_job,
            args=(job_id, clean_prompt, req_conv, clean_mode),
            daemon=True,
        )
        t.start()
        return self.get_job(job_id) or {"id": job_id, "status": "running"}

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
        try:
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
                    status = "completed"
                    resolved_conv = str(data.get("conversation_id") or conv_id)
                    response_text = str(data.get("response") or raw_out)
                    duration = float(data.get("duration_seconds") or 0.0)
                except json.JSONDecodeError:
                    status = "completed"
                    response_text = raw_out
            else:
                error_text = ((res.stderr or "") + "\n" + raw_out).strip()[:2000] or f"Exit code {res.returncode}"
        except Exception as exc:
            error_text = str(exc)[:2000]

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
