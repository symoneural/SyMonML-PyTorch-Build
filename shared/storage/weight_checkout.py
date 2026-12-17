"""MinIO -> Local NVMe Weight Checkout / Check-In Control Plane with Tamper-Evident Audit Trail.

Architecture boundary:
- Python control plane pulls weights from MinIO onto local NVMe staging, verifies SHA-256,
  enforces shared (`ro`) / exclusive (`rw`) leases, and records an append-only SHA-256
  hash-chained audit trail in a `0600` SQLite WAL ledger.
- Native C++/CUDA engines (`engine/cuda/`, `engine/cpp/`) strictly receive local filesystem
  paths and never link S3, MinIO, HTTP, or object-store credentials.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Protocol

from shared.storage.minio_cli import (
    MINIO_ALIAS,
    MINIO_BUCKET,
    download_object,
    stat_object,
    upload_object,
    validate_bucket_name,
    validate_object_key,
)

GENESIS_HASH = "0" * 64
VALID_MODES = frozenset({"ro", "rw"})
_HASH_CHUNK_BYTES = 4 * 1024 * 1024  # 4 MiB streaming SHA-256 reads


class StorageTransport(Protocol):
    """Pluggable object-store transport (defaults to `shared.storage.minio_cli` `mc` subprocess)."""

    def stat(self, object_key: str, bucket: str) -> dict[str, Any]: ...
    def download(self, object_key: str, dest_path: Path, bucket: str) -> dict[str, Any]: ...
    def upload(self, src_path: Path, object_key: str, bucket: str) -> dict[str, Any]: ...


class MinioCliTransport:
    def __init__(self, alias: str | None = None) -> None:
        self.alias = alias if alias is not None else MINIO_ALIAS

    def stat(self, object_key: str, bucket: str) -> dict[str, Any]:
        return stat_object(object_key, alias=self.alias, bucket=bucket)

    def download(self, object_key: str, dest_path: Path, bucket: str) -> dict[str, Any]:
        return download_object(object_key, dest_path, alias=self.alias, bucket=bucket)

    def upload(self, src_path: Path, object_key: str, bucket: str) -> dict[str, Any]:
        return upload_object(src_path, object_key, alias=self.alias, bucket=bucket)


@dataclass(frozen=True)
class WeightLease:
    lease_id: str
    bucket: str
    object_key: str
    mode: str
    actor: str
    purpose: str
    local_path: Path
    checkout_sha256: str
    checkout_bytes: int
    status: str
    checked_out_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "lease_id": self.lease_id,
            "bucket": self.bucket,
            "object_key": self.object_key,
            "mode": self.mode,
            "actor": self.actor,
            "purpose": self.purpose,
            "local_path": str(self.local_path),
            "checkout_sha256": self.checkout_sha256,
            "checkout_bytes": self.checkout_bytes,
            "status": self.status,
            "checked_out_at": self.checked_out_at,
        }


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def compute_file_sha256(path: Path) -> tuple[str, int]:
    """Stream SHA-256 hex digest and exact byte length of a local file with sequential fadvise."""
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        if hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_SEQUENTIAL"):
            try:
                os.posix_fadvise(fh.fileno(), 0, 0, os.POSIX_FADV_SEQUENTIAL)
            except OSError:
                pass
        while True:
            chunk = fh.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def _compute_audit_hash(
    prev_hash: str,
    timestamp_utc: str,
    event_type: str,
    lease_id: str | None,
    actor: str,
    bucket: str,
    object_key: str,
    local_path: str | None,
    sha256: str | None,
    size_bytes: int | None,
    details_json: str,
) -> str:
    payload = json.dumps(
        {
            "prev_hash": prev_hash,
            "timestamp_utc": timestamp_utc,
            "event_type": event_type,
            "lease_id": lease_id,
            "actor": actor,
            "bucket": bucket,
            "object_key": object_key,
            "local_path": local_path,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "details_json": details_json,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def default_staging_dir() -> Path:
    env = os.environ.get("SYMON_WEIGHT_STAGING_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    cache_root = Path(os.environ.get("XDG_CACHE_HOME", "").strip() or (Path.home() / ".cache"))
    return cache_root.expanduser() / "symon" / "weight-staging"


def default_ledger_path() -> Path:
    env = os.environ.get("SYMON_WEIGHT_LEDGER_DB", "").strip()
    if env:
        return Path(env).expanduser()
    cache_root = Path(os.environ.get("XDG_CACHE_HOME", "").strip() or (Path.home() / ".cache"))
    return cache_root.expanduser() / "symon" / "weight-checkout-ledger.sqlite"


class WeightCheckoutManager:
    """Manages checked-out weight leases between MinIO and local NVMe with an immutable audit chain."""

    def __init__(
        self,
        staging_dir: Path | None = None,
        ledger_path: Path | None = None,
        default_bucket: str | None = None,
        transport: StorageTransport | None = None,
    ) -> None:
        self.staging_dir = (staging_dir or default_staging_dir()).expanduser().resolve()
        self.ledger_path = (ledger_path or default_ledger_path()).expanduser().resolve()
        self.default_bucket = validate_bucket_name(default_bucket or MINIO_BUCKET)
        self.transport: StorageTransport = transport or MinioCliTransport()
        self._init_storage()

    def _init_storage(self) -> None:
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS weight_leases (
                    lease_id TEXT PRIMARY KEY,
                    bucket TEXT NOT NULL,
                    object_key TEXT NOT NULL,
                    mode TEXT NOT NULL CHECK(mode IN ('ro', 'rw')),
                    actor TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    local_path TEXT NOT NULL,
                    checkout_sha256 TEXT NOT NULL,
                    checkout_bytes INTEGER NOT NULL,
                    expected_sha256 TEXT,
                    status TEXT NOT NULL CHECK(status IN ('checked_out', 'checked_in', 'released')),
                    checkin_object_key TEXT,
                    checkin_sha256 TEXT,
                    checkin_bytes INTEGER,
                    local_reclaimed INTEGER NOT NULL DEFAULT 0,
                    checked_out_at TEXT NOT NULL,
                    closed_at TEXT
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_weight_leases_active "
                "ON weight_leases(bucket, object_key, status);"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS weight_audit_log (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_utc TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    lease_id TEXT,
                    actor TEXT NOT NULL,
                    bucket TEXT NOT NULL,
                    object_key TEXT NOT NULL,
                    local_path TEXT,
                    sha256 TEXT,
                    size_bytes INTEGER,
                    details_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()
        try:
            os.chmod(self.ledger_path, 0o600)
        except OSError:
            pass

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.ledger_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = FULL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _append_audit(
        self,
        conn: sqlite3.Connection,
        *,
        event_type: str,
        lease_id: str | None,
        actor: str,
        bucket: str,
        object_key: str,
        local_path: str | None = None,
        sha256: str | None = None,
        size_bytes: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> str:
        row = conn.execute(
            "SELECT entry_hash FROM weight_audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = str(row["entry_hash"]) if row is not None else GENESIS_HASH
        ts = _utc_now()
        details_json = json.dumps(details or {}, sort_keys=True, separators=(",", ":"))
        entry_hash = _compute_audit_hash(
            prev_hash=prev_hash,
            timestamp_utc=ts,
            event_type=event_type,
            lease_id=lease_id,
            actor=actor,
            bucket=bucket,
            object_key=object_key,
            local_path=local_path,
            sha256=sha256,
            size_bytes=size_bytes,
            details_json=details_json,
        )
        conn.execute(
            """
            INSERT INTO weight_audit_log(
                timestamp_utc, event_type, lease_id, actor, bucket, object_key,
                local_path, sha256, size_bytes, details_json, prev_hash, entry_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                event_type,
                lease_id,
                actor,
                bucket,
                object_key,
                local_path,
                sha256,
                size_bytes,
                details_json,
                prev_hash,
                entry_hash,
            ),
        )
        return entry_hash

    def _staged_path_for(self, lease_id: str, bucket: str, object_key: str) -> Path:
        # Confine staged weights strictly inside self.staging_dir/<bucket>/<lease_id>/<object_key>.
        rel = Path(bucket) / lease_id / Path(object_key)
        candidate = (self.staging_dir / rel).resolve()
        candidate.relative_to(self.staging_dir)
        return candidate

    def checkout(
        self,
        object_key: str,
        *,
        actor: str = "symon-cuda",
        purpose: str = "inference",
        mode: str = "ro",
        bucket: str | None = None,
        expected_sha256: str | None = None,
    ) -> WeightLease:
        """Pull an object from MinIO onto local NVMe, verify SHA-256, and issue a tracked lease."""
        key = validate_object_key(object_key)
        bkt = validate_bucket_name(bucket or self.default_bucket)
        if mode not in VALID_MODES:
            raise ValueError(f"Unsupported checkout mode {mode!r}; expected 'ro' or 'rw'")
        clean_actor = (actor or "").strip() or "unknown"
        clean_purpose = (purpose or "").strip() or "unspecified"
        exp_sha = expected_sha256.strip().lower() if expected_sha256 else None

        # Step 1: Check shared/exclusive lease conflict under IMMEDIATE write transaction.
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            active = conn.execute(
                """
                SELECT lease_id, mode, actor FROM weight_leases
                WHERE bucket = ? AND object_key = ? AND status = 'checked_out'
                """,
                (bkt, key),
            ).fetchall()
            if active:
                conflict = any(r["mode"] == "rw" for r in active) or mode == "rw"
                if conflict:
                    holders = [
                        {"lease_id": r["lease_id"], "mode": r["mode"], "actor": r["actor"]}
                        for r in active
                    ]
                    self._append_audit(
                        conn,
                        event_type="checkout_rejected",
                        lease_id=None,
                        actor=clean_actor,
                        bucket=bkt,
                        object_key=key,
                        details={"reason": "lease_conflict", "requested_mode": mode, "holders": holders},
                    )
                    conn.commit()
                    raise RuntimeError(
                        f"Lease conflict for {bkt}/{key} (requested={mode}, active={holders})"
                    )
            conn.commit()
        finally:
            conn.close()

        # Step 2: Pull from MinIO to an atomic partial file on local NVMe and compute SHA-256.
        lease_id = f"wl_{uuid.uuid4().hex[:16]}"
        final_path = self._staged_path_for(lease_id, bkt, key)
        final_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = final_path.with_name(f".{final_path.name}.part.{os.getpid()}")
        if part_path.exists():
            part_path.unlink()

        dl = self.transport.download(key, part_path, bkt)
        if not dl.get("ok") or not part_path.is_file():
            if part_path.exists():
                part_path.unlink(missing_ok=True)
            err = str(dl.get("error") or "download failed")
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                self._append_audit(
                    conn,
                    event_type="checkout_rejected",
                    lease_id=lease_id,
                    actor=clean_actor,
                    bucket=bkt,
                    object_key=key,
                    details={"reason": "download_failed", "error": err},
                )
                conn.commit()
            finally:
                conn.close()
            raise RuntimeError(f"MinIO checkout download failed for {bkt}/{key}: {err}")

        actual_sha, actual_bytes = compute_file_sha256(part_path)
        if exp_sha and actual_sha != exp_sha:
            part_path.unlink(missing_ok=True)
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                self._append_audit(
                    conn,
                    event_type="checkout_rejected",
                    lease_id=lease_id,
                    actor=clean_actor,
                    bucket=bkt,
                    object_key=key,
                    sha256=actual_sha,
                    size_bytes=actual_bytes,
                    details={"reason": "sha256_mismatch", "expected_sha256": exp_sha},
                )
                conn.commit()
            finally:
                conn.close()
            raise ValueError(
                f"SHA-256 mismatch on checkout of {bkt}/{key}: expected {exp_sha}, got {actual_sha}"
            )

        # Flush staged weight to NVMe before atomic rename and enforce 0400 read-only perms for 'ro'.
        with part_path.open("rb") as sync_fh:
            os.fsync(sync_fh.fileno())
        os.chmod(part_path, 0o400 if mode == "ro" else 0o600)
        os.replace(part_path, final_path)

        # Step 3: Commit lease and audit entry atomically (re-verifying no concurrent rw race).
        checked_out_at = _utc_now()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            active = conn.execute(
                """
                SELECT lease_id, mode, actor FROM weight_leases
                WHERE bucket = ? AND object_key = ? AND status = 'checked_out'
                """,
                (bkt, key),
            ).fetchall()
            if active and (any(r["mode"] == "rw" for r in active) or mode == "rw"):
                conn.rollback()
                os.chmod(final_path, 0o600)
                final_path.unlink(missing_ok=True)
                raise RuntimeError(f"Concurrent lease race detected for {bkt}/{key}")

            conn.execute(
                """
                INSERT INTO weight_leases(
                    lease_id, bucket, object_key, mode, actor, purpose, local_path,
                    checkout_sha256, checkout_bytes, expected_sha256, status, checked_out_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'checked_out', ?)
                """,
                (
                    lease_id,
                    bkt,
                    key,
                    mode,
                    clean_actor,
                    clean_purpose,
                    str(final_path),
                    actual_sha,
                    actual_bytes,
                    exp_sha,
                    checked_out_at,
                ),
            )
            self._append_audit(
                conn,
                event_type="checkout",
                lease_id=lease_id,
                actor=clean_actor,
                bucket=bkt,
                object_key=key,
                local_path=str(final_path),
                sha256=actual_sha,
                size_bytes=actual_bytes,
                details={
                    "mode": mode,
                    "purpose": clean_purpose,
                    "expected_sha256_verified": bool(exp_sha),
                },
            )
            conn.commit()
        finally:
            conn.close()

        return WeightLease(
            lease_id=lease_id,
            bucket=bkt,
            object_key=key,
            mode=mode,
            actor=clean_actor,
            purpose=clean_purpose,
            local_path=final_path,
            checkout_sha256=actual_sha,
            checkout_bytes=actual_bytes,
            status="checked_out",
            checked_out_at=checked_out_at,
        )

    def checkin(
        self,
        lease_id: str,
        *,
        actor: str | None = None,
        upload: bool = False,
        dest_object_key: str | None = None,
        output_path: Path | None = None,
        reclaim_local: bool = False,
        note: str = "",
    ) -> dict[str, Any]:
        """Verify local file integrity, optionally upload back to MinIO, close lease, and record audit."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM weight_leases WHERE lease_id = ?", (lease_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown lease_id: {lease_id}")
            if row["status"] != "checked_out":
                raise ValueError(f"Lease {lease_id} is already {row['status']}")
            lease = dict(row)
        finally:
            conn.close()

        checkin_actor = (actor or "").strip() or str(lease["actor"])
        bkt = str(lease["bucket"])
        orig_key = str(lease["object_key"])
        staged_path = Path(str(lease["local_path"]))
        target_file = output_path.expanduser().resolve() if output_path else staged_path

        if not target_file.is_file():
            raise FileNotFoundError(f"Check-in file missing on disk: {target_file}")

        cur_sha, cur_bytes = compute_file_sha256(target_file)
        modified = (cur_sha != str(lease["checkout_sha256"])) or (target_file != staged_path)

        if modified and lease["mode"] == "ro" and target_file == staged_path:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                self._append_audit(
                    conn,
                    event_type="checkin_rejected",
                    lease_id=lease_id,
                    actor=checkin_actor,
                    bucket=bkt,
                    object_key=orig_key,
                    local_path=str(target_file),
                    sha256=cur_sha,
                    size_bytes=cur_bytes,
                    details={"reason": "readonly_file_tampered"},
                )
                conn.commit()
            finally:
                conn.close()
            raise RuntimeError(
                f"Read-only checked-out weight {staged_path} was unexpectedly modified!"
            )

        dest_key = validate_object_key(dest_object_key) if dest_object_key else orig_key
        uploaded = False
        remote_verified = False

        if upload:
            if dest_key == orig_key and lease["mode"] == "ro" and modified:
                raise ValueError(
                    "Cannot overwrite original object_key from an 'ro' lease; provide dest_object_key or use mode='rw'."
                )
            up = self.transport.upload(target_file, dest_key, bkt)
            if not up.get("ok"):
                err = str(up.get("error") or "upload failed")
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    self._append_audit(
                        conn,
                        event_type="checkin_rejected",
                        lease_id=lease_id,
                        actor=checkin_actor,
                        bucket=bkt,
                        object_key=dest_key,
                        local_path=str(target_file),
                        sha256=cur_sha,
                        size_bytes=cur_bytes,
                        details={"reason": "upload_failed", "error": err},
                    )
                    conn.commit()
                finally:
                    conn.close()
                raise RuntimeError(f"MinIO check-in upload failed for {bkt}/{dest_key}: {err}")

            st = self.transport.stat(dest_key, bkt)
            if not st.get("ok") or int(st.get("size_bytes", -1)) != cur_bytes:
                raise RuntimeError(
                    f"MinIO post-upload verification failed for {bkt}/{dest_key}: {st}"
                )
            uploaded = True
            remote_verified = True

        # Zero-data-loss policy: refuse reclaiming modified local artifacts unless upload was verified.
        reclaimed = False
        if reclaim_local:
            if modified and not remote_verified:
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE;")
                    self._append_audit(
                        conn,
                        event_type="checkin_rejected",
                        lease_id=lease_id,
                        actor=checkin_actor,
                        bucket=bkt,
                        object_key=dest_key,
                        local_path=str(staged_path),
                        sha256=cur_sha,
                        size_bytes=cur_bytes,
                        details={"reason": "reclaim_blocked_unverified_modification"},
                    )
                    conn.commit()
                finally:
                    conn.close()
                raise ValueError(
                    "Refusing to reclaim modified local weight file without verified MinIO upload."
                )
            if staged_path.is_file():
                try:
                    os.chmod(staged_path, 0o600)
                except OSError:
                    pass
                staged_path.unlink()
                reclaimed = True
                self._prune_empty_lease_dirs(staged_path.parent)

        new_status = "checked_in" if (uploaded or modified) else "released"
        event_type = "checkin" if new_status == "checked_in" else "release"
        closed_at = _utc_now()

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                UPDATE weight_leases
                SET status = ?,
                    checkin_object_key = ?,
                    checkin_sha256 = ?,
                    checkin_bytes = ?,
                    local_reclaimed = ?,
                    closed_at = ?
                WHERE lease_id = ?
                """,
                (
                    new_status,
                    dest_key if uploaded else None,
                    cur_sha,
                    cur_bytes,
                    1 if reclaimed else 0,
                    closed_at,
                    lease_id,
                ),
            )
            entry_hash = self._append_audit(
                conn,
                event_type=event_type,
                lease_id=lease_id,
                actor=checkin_actor,
                bucket=bkt,
                object_key=dest_key if uploaded else orig_key,
                local_path=str(target_file),
                sha256=cur_sha,
                size_bytes=cur_bytes,
                details={
                    "modified": modified,
                    "uploaded": uploaded,
                    "remote_verified": remote_verified,
                    "local_reclaimed": reclaimed,
                    "note": note,
                },
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "ok": True,
            "lease_id": lease_id,
            "status": new_status,
            "bucket": bkt,
            "object_key": dest_key if uploaded else orig_key,
            "sha256": cur_sha,
            "size_bytes": cur_bytes,
            "modified": modified,
            "uploaded": uploaded,
            "remote_verified": remote_verified,
            "local_reclaimed": reclaimed,
            "audit_entry_hash": entry_hash,
            "closed_at": closed_at,
        }

    def _prune_empty_lease_dirs(self, directory: Path) -> None:
        cur = directory.resolve()
        while cur != self.staging_dir and self.staging_dir in cur.parents:
            try:
                cur.rmdir()
            except OSError:
                break
            cur = cur.parent

    def list_leases(self, active_only: bool = False) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            sql = "SELECT * FROM weight_leases"
            if active_only:
                sql += " WHERE status = 'checked_out'"
            sql += " ORDER BY checked_out_at DESC"
            return [dict(r) for r in conn.execute(sql).fetchall()]
        finally:
            conn.close()

    def audit_log(self, limit: int = 50, lease_id: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if lease_id:
                rows = conn.execute(
                    "SELECT * FROM weight_audit_log WHERE lease_id = ? ORDER BY seq ASC",
                    (lease_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM weight_audit_log ORDER BY seq DESC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                item["details"] = json.loads(item.pop("details_json"))
                out.append(item)
            return out
        finally:
            conn.close()

    def verify_audit_chain(self) -> dict[str, Any]:
        """Recompute every SHA-256 hash link across weight_audit_log to detect any tampering."""
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM weight_audit_log ORDER BY seq ASC").fetchall()
        finally:
            conn.close()

        expected_prev = GENESIS_HASH
        for row in rows:
            if str(row["prev_hash"]) != expected_prev:
                return {
                    "ok": False,
                    "entries_verified": int(row["seq"]) - 1,
                    "broken_seq": int(row["seq"]),
                    "reason": "prev_hash_mismatch",
                }
            recomputed = _compute_audit_hash(
                prev_hash=str(row["prev_hash"]),
                timestamp_utc=str(row["timestamp_utc"]),
                event_type=str(row["event_type"]),
                lease_id=row["lease_id"],
                actor=str(row["actor"]),
                bucket=str(row["bucket"]),
                object_key=str(row["object_key"]),
                local_path=row["local_path"],
                sha256=row["sha256"],
                size_bytes=row["size_bytes"],
                details_json=str(row["details_json"]),
            )
            if recomputed != str(row["entry_hash"]):
                return {
                    "ok": False,
                    "entries_verified": int(row["seq"]) - 1,
                    "broken_seq": int(row["seq"]),
                    "reason": "entry_hash_mismatch",
                }
            expected_prev = recomputed

        return {
            "ok": True,
            "entries_verified": len(rows),
            "head_hash": expected_prev,
        }

    @contextmanager
    def lease(
        self,
        object_key: str,
        *,
        actor: str = "symon-cuda",
        purpose: str = "inference",
        mode: str = "ro",
        bucket: str | None = None,
        expected_sha256: str | None = None,
        reclaim_on_exit: bool = True,
    ) -> Iterator[WeightLease]:
        """Context manager: pull from MinIO -> yield local file path for C++/CUDA -> check in on exit."""
        wlease = self.checkout(
            object_key,
            actor=actor,
            purpose=purpose,
            mode=mode,
            bucket=bucket,
            expected_sha256=expected_sha256,
        )
        try:
            yield wlease
        finally:
            # Only reclaim automatically if unmodified (prevents losing rw output if caller didn't upload).
            try:
                cur_sha, _ = compute_file_sha256(wlease.local_path)
                safe_reclaim = reclaim_on_exit and (cur_sha == wlease.checkout_sha256)
                self.checkin(
                    wlease.lease_id,
                    actor=actor,
                    upload=False,
                    reclaim_local=safe_reclaim,
                    note="context_exit",
                )
            except Exception:
                # Preserve caller's exception if one is already unwinding.
                pass
