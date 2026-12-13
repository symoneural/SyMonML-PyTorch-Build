"""Compatibility re-export of canonical shared MinIO CLI helpers (`shared.storage.minio_cli`)."""

from __future__ import annotations

import sys
from pathlib import Path

_STACK_ROOT = str(Path(__file__).resolve().parents[3])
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

__all__ = [
    "MINIO_ALIAS",
    "MINIO_BUCKET",
    "STACK_ROOT",
    "TRAINING_ROOT",
    "find_mc",
    "list_artifacts",
    "sync_action",
]
