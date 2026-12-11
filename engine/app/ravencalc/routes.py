"""HTTP surface for RavenCalc inside SymonStack (`engine/app/ravencalc`)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .ravencalc import OPERATIONS, REQUEST_SCHEMA_ID, RavenCalcError, run_request

router = APIRouter(tags=["ravencalc"])


class RavenCalcComputeBody(BaseModel):
    schema_id: str | None = Field(default=None, alias="schema")
    operation: str = Field(..., min_length=1, max_length=64)
    expression: str = Field(..., min_length=1, max_length=4096)
    variable: str | None = Field(default=None, max_length=64)
    point: str | int | float | None = None
    direction: str | None = Field(default=None, max_length=8)
    order: int | None = None
    lower: str | int | float | None = None
    upper: str | int | float | None = None
    subs: dict[str, Any] | None = None
    assume: dict[str, list[str] | str] | None = None
    steps: bool = True

    model_config = {"populate_by_name": True}


def status() -> dict[str, Any]:
    return {
        "id": "ravencalc",
        "name": "RavenCalc Symbolic Engine",
        "ready": True,
        "state": "ready",
        "operations": sorted(OPERATIONS.keys()),
        "prefix": "/api/ravencalc",
    }


@router.get("/health")
def ravencalc_health() -> dict[str, Any]:
    return {"ok": True, "service": "ravencalc", "operations": sorted(OPERATIONS.keys())}


@router.get("/state")
def ravencalc_state() -> dict[str, Any]:
    return status()


@router.post("/compute")
def ravencalc_compute(body: RavenCalcComputeBody) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema": body.schema_id or REQUEST_SCHEMA_ID,
        "operation": body.operation,
        "expression": body.expression,
        "steps": body.steps,
    }
    for key in ("variable", "point", "direction", "order", "lower", "upper", "subs", "assume"):
        val = getattr(body, key)
        if val is not None:
            payload[key] = val
    try:
        return run_request(payload)
    except RavenCalcError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": "ravencalc_error", "messages": list(getattr(exc, "detail", [str(exc)]))},
        ) from exc
