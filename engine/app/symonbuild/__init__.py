# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""SymonBuild (`engine.app.symonbuild`) — read-only OpenEmbedded / BitBake build-capability
inspector and R2 live-cooker guard.

Framework-free Layer 5 domain module (Python stdlib only; no FastAPI/HTTP coupling).
HTTP endpoints are mounted in `engine/api/routes/symonbuild.py` (and `apps.py`).
"""
from __future__ import annotations

import os
from typing import Any

from . import cooker
from .cooker import (
    COOKER_PROGRAMS,
    MNT_SANCTIONED,
    NOT_EXPOSED,
    OE_TOOLS,
    PIN_TREE,
    PRUNE,
    BuildError,
    bitbakes,
    buildable,
    configs,
    cooker_live,
    devtools,
    layers,
)


def status() -> dict[str, Any]:
    """Non-sensitive capability summary (never exposes host paths or tokens)."""
    live = cooker_live()
    return {
        "id": "symonbuild",
        "name": "SymonBuild Capability Inspector",
        "ready": True,
        "read_only": True,
        "configured_token": bool((os.environ.get("SYM_BUILD_TOKEN") or "").strip()),
        "cooker_live": live["live"],
        "safe_to_edit_recipes": live["safe_to_edit_recipes"],
        "endpoints": [
            "/api/symonbuild/health",
            "/api/symonbuild/bitbakes",
            "/api/symonbuild/devtools",
            "/api/symonbuild/configs",
            "/api/symonbuild/layers",
            "/api/symonbuild/cooker-live",
            "/api/symonbuild/buildable",
        ],
    }


__all__ = [
    "BuildError",
    "COOKER_PROGRAMS",
    "MNT_SANCTIONED",
    "NOT_EXPOSED",
    "OE_TOOLS",
    "PIN_TREE",
    "PRUNE",
    "bitbakes",
    "buildable",
    "configs",
    "cooker",
    "cooker_live",
    "devtools",
    "layers",
    "status",
]
