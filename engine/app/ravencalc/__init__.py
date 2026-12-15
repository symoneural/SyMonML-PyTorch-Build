"""RavenCalc symbolic calculus domain module (`engine/app/ravencalc`)."""
from __future__ import annotations

from typing import Any

from .plotter import PLOT_SCHEMA_ID, run_plot
from .ravencalc import OPERATIONS, REQUEST_SCHEMA_ID, RESULT_SCHEMA_ID, RavenCalcError, run_request


def status() -> dict[str, Any]:
    """Capability descriptor consumed by `/api/apps` and `/api/ravencalc/state`."""
    return {
        "id": "ravencalc",
        "name": "RavenCalc Symbolic Engine",
        "ready": True,
        "state": "ready",
        "operations": sorted([*OPERATIONS.keys(), "plot"]),
        "prefix": "/api/ravencalc",
    }


__all__ = [
    "OPERATIONS",
    "PLOT_SCHEMA_ID",
    "REQUEST_SCHEMA_ID",
    "RESULT_SCHEMA_ID",
    "RavenCalcError",
    "run_plot",
    "run_request",
    "status",
]
