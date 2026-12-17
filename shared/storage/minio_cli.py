"""Canonical external MinIO CLI (`mc`) helper shared by `engine/` and `bridges/`.

Zero AGPL code linkage — interacts strictly with the external MinIO S3 server
and `training/sync_artifacts.sh` via subprocess.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[2]
MINIO_ALIAS = os.environ.get("MINIO_ALIAS", "local")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "symon-model-training")
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))
VALID_SYNC_ACTIONS = frozenset({"push", "pull", "verify", "list"})
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._:@+=,-]+$")


def validate_object_key(object_key: str) -> str:
    """Validate and normalize a relative MinIO object key (blocks traversal and control chars)."""
    if not isinstance(object_key, str) or not object_key.strip():
        raise ValueError("object_key must be a non-empty string")
    raw = object_key.strip()
    if "\x00" in raw or raw.startswith("/") or raw.startswith("\\") or "\\" in raw:
        raise ValueError(f"Invalid object_key: {object_key!r}")
    segments = [seg for seg in raw.split("/") if seg]
    if not segments:
        raise ValueError(f"Invalid object_key: {object_key!r}")
    for seg in segments:
        if seg in (".", "..") or not _SAFE_SEGMENT_RE.match(seg):
            raise ValueError(f"Unsafe path segment {seg!r} in object_key {object_key!r}")
    return "/".join(segments)


def validate_bucket_name(bucket: str) -> str:
    if not isinstance(bucket, str) or not bucket.strip():
        raise ValueError("bucket must be a non-empty string")
    cleaned = bucket.strip()
    if not re.match(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", cleaned):
        raise ValueError(f"Invalid MinIO bucket name: {bucket!r}")
    return cleaned


def find_mc() -> str | None:
    """Locate the installed MinIO client (`mc`) binary, if present."""
    for candidate in (
        shutil.which("mc"),
        str(Path.home() / "go/bin/mc"),
        "/usr/local/bin/mc",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def list_artifacts(
    alias: str | None = None,
    bucket: str | None = None,
) -> dict[str, Any]:
    """List objects in the configured MinIO artifact bucket via `mc ls --recursive --json`."""
    target_alias = alias if alias is not None else MINIO_ALIAS
    target_bucket = bucket if bucket is not None else MINIO_BUCKET
    bucket_uri = f"{target_alias}/{target_bucket}"

    mc = find_mc()
    if not mc:
        return {"ok": False, "bucket": bucket_uri, "error": "mc binary not found", "items": []}

    try:
        proc = subprocess.run(
            [mc, "ls", "--recursive", "--json", bucket_uri],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "bucket": bucket_uri, "error": "mc ls timed out", "items": []}
    if proc.returncode != 0:
        return {
            "ok": False,
            "bucket": bucket_uri,
            "error": (proc.stderr or proc.stdout).strip() or f"mc exited {proc.returncode}",
            "items": [],
        }

    items: list[dict[str, Any]] = []
    total_bytes = 0
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") == "file" and "key" in obj:
            size_bytes = int(obj.get("size", 0))
            total_bytes += size_bytes
            items.append(
                {
                    "key": obj["key"],
                    "size_bytes": size_bytes,
                    "size_mb": round(size_bytes / (1024**2), 2),
                    "last_modified": obj.get("lastModified", ""),
                }
            )

    return {
        "ok": True,
        "bucket": bucket_uri,
        "count": len(items),
        "total_gib": round(total_bytes / (1024**3), 2),
        "items": items,
    }


def sync_action(
    action: str = "verify",
    training_root: Path | None = None,
) -> dict[str, Any]:
    """Run `training/sync_artifacts.sh <action>` for push/pull/verify/list."""
    if action not in VALID_SYNC_ACTIONS:
        raise ValueError(f"Unsupported sync action: {action!r} (expected one of {sorted(VALID_SYNC_ACTIONS)})")

    root = training_root if training_root is not None else TRAINING_ROOT
    script = root / "sync_artifacts.sh"
    if not script.is_file():
        return {"ok": False, "action": action, "error": f"sync_artifacts.sh not found at {script}"}

    try:
        proc = subprocess.run(
            ["bash", str(script), action],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "action": action, "exit_code": 124, "stdout": "", "stderr": "sync_artifacts.sh timed out"}
    return {
        "ok": proc.returncode == 0,
        "action": action,
        "exit_code": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def stat_object(
    object_key: str,
    alias: str | None = None,
    bucket: str | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """Query metadata (size, etag, lastModified) for a single MinIO object via `mc stat --json`."""
    key = validate_object_key(object_key)
    target_alias = alias if alias is not None else MINIO_ALIAS
    target_bucket = validate_bucket_name(bucket if bucket is not None else MINIO_BUCKET)
    uri = f"{target_alias}/{target_bucket}/{key}"

    mc = find_mc()
    if not mc:
        return {"ok": False, "uri": uri, "error": "mc binary not found"}

    try:
        proc = subprocess.run(
            [mc, "stat", "--json", uri],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "uri": uri, "error": "mc stat timed out"}
    if proc.returncode != 0:
        return {
            "ok": False,
            "uri": uri,
            "error": (proc.stderr or proc.stdout).strip() or f"mc stat exited {proc.returncode}",
        }

    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("status") == "success" or "size" in obj:
            return {
                "ok": True,
                "uri": uri,
                "key": key,
                "size_bytes": int(obj.get("size", 0)),
                "etag": str(obj.get("etag") or ""),
                "last_modified": str(obj.get("lastModified") or ""),
            }
    return {"ok": False, "uri": uri, "error": "Unparseable mc stat JSON output"}


def download_object(
    object_key: str,
    dest_path: Path,
    alias: str | None = None,
    bucket: str | None = None,
    timeout: int = 1800,
) -> dict[str, Any]:
    """Download one object from MinIO to `dest_path` using `mc cp`."""
    key = validate_object_key(object_key)
    target_alias = alias if alias is not None else MINIO_ALIAS
    target_bucket = validate_bucket_name(bucket if bucket is not None else MINIO_BUCKET)
    uri = f"{target_alias}/{target_bucket}/{key}"

    mc = find_mc()
    if not mc:
        return {"ok": False, "uri": uri, "error": "mc binary not found"}

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [mc, "cp", "--quiet", uri, str(dest_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "uri": uri, "error": "mc cp download timed out"}
    if proc.returncode != 0 or not dest_path.is_file():
        return {
            "ok": False,
            "uri": uri,
            "error": (proc.stderr or proc.stdout).strip() or f"mc cp exited {proc.returncode}",
        }
    return {
        "ok": True,
        "uri": uri,
        "local_path": str(dest_path),
        "size_bytes": dest_path.stat().st_size,
    }


def upload_object(
    src_path: Path,
    object_key: str,
    alias: str | None = None,
    bucket: str | None = None,
    timeout: int = 1800,
) -> dict[str, Any]:
    """Upload one local file `src_path` to MinIO under `object_key` using `mc cp`."""
    if not src_path.is_file():
        return {"ok": False, "error": f"Source file does not exist: {src_path}"}
    key = validate_object_key(object_key)
    target_alias = alias if alias is not None else MINIO_ALIAS
    target_bucket = validate_bucket_name(bucket if bucket is not None else MINIO_BUCKET)
    uri = f"{target_alias}/{target_bucket}/{key}"

    mc = find_mc()
    if not mc:
        return {"ok": False, "uri": uri, "error": "mc binary not found"}

    try:
        proc = subprocess.run(
            [mc, "cp", "--quiet", str(src_path), uri],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "uri": uri, "error": "mc cp upload timed out"}
    if proc.returncode != 0:
        return {
            "ok": False,
            "uri": uri,
            "error": (proc.stderr or proc.stdout).strip() or f"mc cp exited {proc.returncode}",
        }
    return {
        "ok": True,
        "uri": uri,
        "size_bytes": src_path.stat().st_size,
    }
