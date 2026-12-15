"""Online SQLite hot backups, SHA-256 verification, retention pruning & recovery manager."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

API_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_BACKUP_DIR = Path(os.environ.get("SYMON_BACKUP_DIR", str(API_DATA_DIR / "backups")))

_SAFE_SNAP_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def discover_databases(data_dir: Path | None = None) -> list[Path]:
    """Return existing runtime SQLite databases across auth, billing, memory, dots, IDE & MCP cache."""
    base = Path(data_dir or API_DATA_DIR)
    candidates: list[Path] = []
    for env_key in (
        "SYMON_AUTH_DB",
        "SYMON_BILLING_DB",
        "SYMON_FEEDBACK_DB",
        "SYMON_DOT_DB",
        "SYMON_IDE_DB",
        "SYMON_MEMORY_DB",
        "SYMON_USER_MEMORY_DB",
        "SYMON_OPEN_MCP_CACHE_DB",
    ):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            candidates.append(Path(raw))
    for name in (
        "symon_auth.sqlite3",
        "symon_billing.sqlite3",
        "symon_feedback.sqlite3",
        "symon_dots.sqlite3",
        "symon_ide_jobs.sqlite3",
        "symon_memory.sqlite3",
        "user_memory.sqlite3",
        "open_mcp_cache.sqlite3",
    ):
        candidates.append(base / name)
    seen: set[Path] = set()
    out: list[Path] = []
    for p in candidates:
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp.is_file() and rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


class SqliteBackupManager:
    """Thread-safe online SQLite hot-snapshot manager using `sqlite3.Connection.backup()`."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        backup_dir: Path | None = None,
        keep_last: int | None = None,
    ) -> None:
        self.data_dir = Path(data_dir or API_DATA_DIR)
        self.backup_dir = Path(backup_dir or os.environ.get("SYMON_BACKUP_DIR", str(self.data_dir / "backups")))
        self.keep_last = max(1, int(keep_last if keep_last is not None else os.environ.get("SYMON_BACKUP_KEEP_LAST", "12")))
        self._lock = threading.Lock()
        self._seq = 0
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        self._last_run: dict[str, Any] | None = None

    def _next_snapshot_id(self, label: str) -> str:
        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", (label or "snap").strip())[:24] or "snap"
        self._seq += 1
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        nonce = secrets.token_hex(2)
        return f"{stamp}_{self._seq:03d}_{os.getpid()}_{nonce}_{safe_label}"

    def _resolve_snapshot_dir(self, snapshot_id: str | None) -> Path:
        if snapshot_id is None:
            snaps = self._sorted_snapshot_dirs()
            if not snaps:
                raise FileNotFoundError("No snapshots available")
            return snaps[0]
        clean = str(snapshot_id).strip()
        if not _SAFE_SNAP_RE.match(clean):
            raise ValueError(f"Invalid snapshot_id: {snapshot_id!r}")
        target = (self.backup_dir / clean).resolve()
        if target.parent != self.backup_dir.resolve() or not target.is_dir():
            raise FileNotFoundError(f"Snapshot not found: {clean}")
        return target

    def _sorted_snapshot_dirs(self) -> list[Path]:
        if not self.backup_dir.is_dir():
            return []
        dirs = [d for d in self.backup_dir.iterdir() if d.is_dir() and (d / "manifest.json").is_file()]
        dirs.sort(key=lambda p: p.name, reverse=True)
        return dirs

    @staticmethod
    def _integrity_ok(db_path: Path) -> str:
        con: sqlite3.Connection | None = None
        try:
            con = sqlite3.connect(str(db_path), timeout=10.0)
            row = con.execute("PRAGMA integrity_check").fetchone()
            return str(row[0] if row else "unknown")
        except sqlite3.DatabaseError as exc:
            return f"error: {exc}"
        finally:
            if con is not None:
                con.close()

    def run_backup(self, *, label: str = "manual", sync_minio: bool = False) -> dict[str, Any]:
        """Create a consistent online WAL-safe snapshot across all discovered runtime DBs."""
        t0 = time.perf_counter()
        with self._lock:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            lock_path = self.backup_dir / ".backup.lock"
            with lock_path.open("a+") as lock_fh:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                try:
                    return self._run_backup_locked(label=label, sync_minio=sync_minio, t0=t0)
                finally:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def _run_backup_locked(self, *, label: str, sync_minio: bool, t0: float) -> dict[str, Any]:
            snap_id = self._next_snapshot_id(label)
            snap_dir = self.backup_dir / snap_id
            tmp_dir = self.backup_dir / f".{snap_id}.tmp"
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)

            dbs = discover_databases(self.data_dir)
            records: list[dict[str, Any]] = []
            all_ok = True
            try:
                for src_db in dbs:
                    dst_db = tmp_dir / src_db.name
                    src_con = sqlite3.connect(str(src_db), timeout=15.0)
                    dst_con = sqlite3.connect(str(dst_db), timeout=15.0)
                    try:
                        src_con.execute("PRAGMA busy_timeout = 15000")
                        dst_con.execute("PRAGMA busy_timeout = 15000")
                        src_con.backup(dst_con, pages=256, sleep=0.005)
                    finally:
                        dst_con.close()
                        src_con.close()

                    integ = self._integrity_ok(dst_db)
                    ok_file = integ.lower() == "ok"
                    if not ok_file:
                        all_ok = False
                    records.append(
                        {
                            "name": src_db.name,
                            "source_path": str(src_db),
                            "size_bytes": dst_db.stat().st_size,
                            "sha256": _sha256_file(dst_db),
                            "integrity_check": integ,
                            "ok": ok_file,
                        }
                    )

                manifest = {
                    "schema": "symon/backup-manifest/v1",
                    "snapshot_id": snap_id,
                    "label": label,
                    "created_utc": _utc_now_iso(),
                    "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "database_count": len(records),
                    "total_bytes": sum(int(r["size_bytes"]) for r in records),
                    "all_ok": all_ok,
                    "databases": records,
                }
                (tmp_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                os.replace(tmp_dir, snap_dir)
            except Exception:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                raise

            pruned: list[str] = []
            for old_dir in self._sorted_snapshot_dirs()[self.keep_last :]:
                shutil.rmtree(old_dir, ignore_errors=True)
                pruned.append(old_dir.name)

            minio_sync = None
            if sync_minio:
                minio_sync = self._mirror_to_minio(snap_dir)

            out = {**manifest, "pruned": pruned, "minio_sync": minio_sync}
            self._last_run = out
            return out

    @staticmethod
    def _mirror_to_minio(snap_dir: Path) -> dict[str, Any]:
        from engine.api.hooks.minio_hook import MINIO_ALIAS, MINIO_BUCKET, find_mc

        mc = find_mc()
        if not mc:
            return {"ok": False, "detail": "mc binary not found"}
        dest = f"{MINIO_ALIAS}/{MINIO_BUCKET}/backups/sqlite/{snap_dir.name}"
        proc = subprocess.run([mc, "cp", "--recursive", str(snap_dir) + "/", dest], capture_output=True, text=True, timeout=30)
        return {
            "ok": proc.returncode == 0,
            "destination": dest,
            "detail": (proc.stderr or proc.stdout).strip()[:240] if proc.returncode != 0 else "mirrored",
        }

    def verify_backup(self, snapshot_id: str | None = None) -> dict[str, Any]:
        """Verify SHA-256 digests and run SQLite `PRAGMA integrity_check` across a snapshot."""
        snap_dir = self._resolve_snapshot_dir(snapshot_id)
        manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
        checks: list[dict[str, Any]] = []
        all_ok = True
        for entry in manifest.get("databases") or []:
            fpath = snap_dir / str(entry.get("name") or "")
            if not fpath.is_file():
                all_ok = False
                checks.append({"name": entry.get("name"), "ok": False, "error": "missing_file"})
                continue
            sha = _sha256_file(fpath)
            integ = self._integrity_ok(fpath)
            match_sha = sha == entry.get("sha256")
            ok = match_sha and integ.lower() == "ok"
            if not ok:
                all_ok = False
            checks.append(
                {
                    "name": fpath.name,
                    "sha256_match": match_sha,
                    "integrity_check": integ,
                    "size_bytes": fpath.stat().st_size,
                    "ok": ok,
                }
            )
        return {
            "ok": all_ok,
            "snapshot_id": snap_dir.name,
            "created_utc": manifest.get("created_utc"),
            "verified_count": len(checks),
            "checks": checks,
        }

    def restore_backup(
        self,
        snapshot_id: str,
        *,
        target_dir: Path | None = None,
        allow_live_overwrite: bool = False,
    ) -> dict[str, Any]:
        """Restore a verified snapshot safely (staging directory by default unless explicitly permitted)."""
        ver = self.verify_backup(snapshot_id)
        if not ver.get("ok"):
            raise RuntimeError(f"Snapshot {snapshot_id} failed integrity/checksum verification; restore aborted.")
        snap_dir = self._resolve_snapshot_dir(snapshot_id)
        if target_dir is None:
            if not allow_live_overwrite:
                dest_dir = self.backup_dir / f"restored_{snap_dir.name}"
            else:
                dest_dir = self.data_dir
        else:
            dest_dir = Path(target_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        restored: list[str] = []
        manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest.get("databases") or []:
            name = str(entry["name"])
            src = snap_dir / name
            dst = dest_dir / name
            if dst.is_file() and allow_live_overwrite and dest_dir.resolve() == self.data_dir.resolve():
                safety = dest_dir / f"{name}.pre_restore_{int(time.time())}"
                shutil.copy2(dst, safety)
            src_con = sqlite3.connect(str(src), timeout=15.0)
            dst_con = sqlite3.connect(str(dst), timeout=15.0)
            try:
                src_con.backup(dst_con, pages=256, sleep=0.005)
            finally:
                dst_con.close()
                src_con.close()
            restored.append(name)
        return {
            "ok": True,
            "snapshot_id": snap_dir.name,
            "target_dir": str(dest_dir),
            "restored_count": len(restored),
            "restored_files": restored,
        }

    def list_backups(self) -> dict[str, Any]:
        snaps: list[dict[str, Any]] = []
        for d in self._sorted_snapshot_dirs():
            try:
                m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
                snaps.append(m)
            except Exception:
                continue
        live_dbs = [
            {"name": p.name, "path": str(p), "size_bytes": p.stat().st_size}
            for p in discover_databases(self.data_dir)
        ]
        return {
            "ok": True,
            "backup_dir": str(self.backup_dir),
            "keep_last": self.keep_last,
            "scheduler_running": bool(self._scheduler_thread and self._scheduler_thread.is_alive()),
            "live_databases": live_dbs,
            "snapshot_count": len(snaps),
            "snapshots": snaps,
            "last_run": self._last_run,
        }

    def start_scheduler(self, interval_sec: float | None = None) -> None:
        if os.environ.get("SYMON_BACKUP_AUTOSCHEDULE", "1") == "0":
            return
        period = max(60.0, float(interval_sec or os.environ.get("SYMON_BACKUP_INTERVAL_SEC", "3600")))
        with self._lock:
            if self._scheduler_thread and self._scheduler_thread.is_alive():
                return
            self._scheduler_stop.clear()

            def _loop() -> None:
                # Delay slightly on cold boot so server startup stays instant.
                if self._scheduler_stop.wait(10.0):
                    return
                while not self._scheduler_stop.is_set():
                    try:
                        self.run_backup(label="scheduled", sync_minio=False)
                    except Exception:
                        pass
                    if self._scheduler_stop.wait(period):
                        break

            th = threading.Thread(target=_loop, name="symon-sqlite-backup", daemon=True)
            th.start()
            self._scheduler_thread = th

    def stop_scheduler(self) -> None:
        self._scheduler_stop.set()


_DEFAULT_BACKUP_MANAGER: SqliteBackupManager | None = None
_BM_LOCK = threading.Lock()


def get_backup_manager() -> SqliteBackupManager:
    global _DEFAULT_BACKUP_MANAGER
    if _DEFAULT_BACKUP_MANAGER is None:
        with _BM_LOCK:
            if _DEFAULT_BACKUP_MANAGER is None:
                _DEFAULT_BACKUP_MANAGER = SqliteBackupManager()
    return _DEFAULT_BACKUP_MANAGER
