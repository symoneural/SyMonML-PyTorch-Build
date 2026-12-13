"""Standalone MCP MinIO compatibility wrapper delegating to `shared.storage.minio_cli`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_STACK_ROOT = str(Path(__file__).resolve().parents[4])
if _STACK_ROOT not in sys.path:
    sys.path.insert(0, _STACK_ROOT)

from shared.storage.minio_cli import (  # noqa: E402
    MINIO_ALIAS,
    MINIO_BUCKET,
    STACK_ROOT,
    TRAINING_ROOT,
    find_mc,
    list_artifacts,
    sync_action,
)


def list_minio_artifacts() -> dict[str, Any]:
    """Return MinIO artifact listing via the canonical shared helper."""
    return list_artifacts()


def sync_minio_artifact(action: str = "verify") -> dict[str, Any]:
    """Run a MinIO artifact sync action via the canonical shared helper."""
    return sync_action(action=action)


__all__ = [
    "MINIO_ALIAS",
    "MINIO_BUCKET",
    "STACK_ROOT",
    "TRAINING_ROOT",
    "find_mc",
    "list_minio_artifacts",
    "sync_minio_artifact",
]
