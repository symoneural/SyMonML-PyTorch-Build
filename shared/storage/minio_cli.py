"""Canonical external MinIO CLI (`mc`) helper shared by `engine/` and `bridges/`.

Zero AGPL code linkage — interacts strictly with the external MinIO S3 server
and `training/sync_artifacts.sh` via subprocess.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[2]
MINIO_ALIAS = os.environ.get("MINIO_ALIAS", "local")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "symon-model-training")
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))
VALID_SYNC_ACTIONS = frozenset({"push", "pull", "verify", "list"})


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
