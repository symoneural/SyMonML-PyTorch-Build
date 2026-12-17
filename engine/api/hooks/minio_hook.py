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
    download_object,
    find_mc,
    list_artifacts,
    stat_object,
    sync_action,
    upload_object,
    validate_object_key,
)
from shared.storage.weight_checkout import (  # noqa: E402
    WeightCheckoutManager,
    WeightLease,
    compute_file_sha256,
)

__all__ = [
    "MINIO_ALIAS",
    "MINIO_BUCKET",
    "STACK_ROOT",
    "TRAINING_ROOT",
    "WeightCheckoutManager",
    "WeightLease",
    "compute_file_sha256",
    "download_object",
    "find_mc",
    "list_artifacts",
    "stat_object",
    "sync_action",
    "upload_object",
    "validate_object_key",
]
