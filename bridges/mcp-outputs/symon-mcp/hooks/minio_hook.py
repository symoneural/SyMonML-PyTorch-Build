"""
bridges/mcp-outputs/symon-mcp/hooks/minio_hook.py — Standalone MinIO CLI/S3 Hook for MCP.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[4]
MINIO_ALIAS = os.environ.get("MINIO_ALIAS", "local")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "symon-model-training")
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))


def _find_mc() -> str | None:
    for c in (shutil.which("mc"), str(Path.home() / "go/bin/mc"), "/usr/local/bin/mc"):
        if c and Path(c).is_file():
            return c
    return None


def list_minio_artifacts() -> dict[str, Any]:
    mc = _find_mc()
    bucket_uri = f"{MINIO_ALIAS}/{MINIO_BUCKET}"
    if not mc:
        return {"ok": False, "bucket": bucket_uri, "error": "mc binary not found", "items": []}
    proc = subprocess.run([mc, "ls", "--recursive", "--json", bucket_uri], capture_output=True, text=True, timeout=15)
    if proc.returncode != 0:
        return {"ok": False, "bucket": bucket_uri, "error": (proc.stderr or proc.stdout).strip(), "items": []}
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
            sz = int(obj.get("size", 0))
            total_bytes += sz
            items.append(
                {
                    "key": obj["key"],
                    "size_bytes": sz,
                    "size_mb": round(sz / (1024**2), 2),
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


def sync_minio_artifact(action: str = "verify") -> dict[str, Any]:
    if action not in {"push", "pull", "verify", "list"}:
        raise ValueError(f"action must be one of push, pull, verify, list (got {action!r})")
    script = TRAINING_ROOT / "sync_artifacts.sh"
    if not script.is_file():
        return {"ok": False, "error": f"sync_artifacts.sh not found at {script}"}
    proc = subprocess.run(["bash", str(script), action], capture_output=True, text=True, timeout=600)
    return {
        "ok": proc.returncode == 0,
        "action": action,
        "exit_code": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }
