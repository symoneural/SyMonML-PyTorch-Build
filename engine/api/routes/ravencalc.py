"""HTTP surface for RavenCalc inside `engine/api/routes/ravencalc.py`."""
from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from engine.api.dependencies import make_ravencalc_guard
from engine.app.ravencalc import (
    OPERATIONS,
    PLOT_SCHEMA_ID,
    REQUEST_SCHEMA_ID,
    RavenCalcError,
    run_plot,
    run_request,
    status as ravencalc_status,
)

_FALLBACK_RATE_LOCK = threading.Lock()
_FALLBACK_RATE_BUCKETS: dict[str, list[float]] = {}
_FALLBACK_RPM = 60


def _default_rate_limit(request: Request) -> None:
    ip = (request.client.host if request.client else "") or "local"
    rpm = 240 if ip in ("127.0.0.1", "::1", "testclient", "testserver") else _FALLBACK_RPM
    now = time.monotonic()
    with _FALLBACK_RATE_LOCK:
        hits = [t for t in _FALLBACK_RATE_BUCKETS.get(ip, []) if now - t < 60.0]
        if len(hits) >= rpm:
            raise HTTPException(status_code=429, detail="RavenCalc rate limit exceeded. Try again shortly.")
        hits.append(now)
        _FALLBACK_RATE_BUCKETS[ip] = hits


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
    at: dict[str, Any] | None = None
    subs: dict[str, Any] | None = None
    digits: int | None = Field(default=None, ge=0, le=200)
    assume: dict[str, list[str] | str] | None = None
    steps: bool = True
    idempotency_key: str | None = Field(default=None, max_length=128)

    model_config = {"populate_by_name": True}


class RavenCalcPlotBody(BaseModel):
    schema_id: str | None = Field(default=None, alias="schema")
    expression: str | None = Field(default=None, max_length=4096)
    expressions: list[str] | None = Field(default=None, max_length=4)
    variable: str = Field(default="x", min_length=1, max_length=64)
    x_min: float = Field(default=-10.0)
    x_max: float = Field(default=10.0)
    samples: int = Field(default=160, ge=20, le=300)
    include_derivative: bool = False
    assume: dict[str, list[str] | str] | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)

    model_config = {"populate_by_name": True}


def build_router(rt: Any | None = None) -> APIRouter:
    """Build `/api/ravencalc` APIRouter with FastAPI-injected auth/rate/billing guard."""
    router = APIRouter(tags=["ravencalc"])
    guard_fn = make_ravencalc_guard(rt) if rt is not None else None

    @router.get("/health")
    def ravencalc_health() -> dict[str, Any]:
        return {"ok": True, "service": "ravencalc", "operations": sorted([*OPERATIONS.keys(), "plot"])}

    @router.get("/state")
    def ravencalc_state() -> dict[str, Any]:
        return ravencalc_status()

    @router.post("/compute")
    def ravencalc_compute(
        body: RavenCalcComputeBody,
        request: Request,
        _rl: None = Depends(_default_rate_limit),
    ) -> dict[str, Any]:
        guard_ctx = guard_fn(request, f"compute:{body.operation}", body.idempotency_key or "") if guard_fn else None

        payload: dict[str, Any] = {
            "schema": body.schema_id or REQUEST_SCHEMA_ID,
            "operation": body.operation,
            "expression": body.expression,
        }
        if body.steps and body.operation == "differentiate":
            payload["steps"] = True
        for key in ("variable", "direction", "order", "digits", "assume"):
            val = getattr(body, key)
            if val is not None:
                payload[key] = val
        for bound_key in ("point", "lower", "upper"):
            bval = getattr(body, bound_key)
            if bval is not None:
                payload[bound_key] = str(bval)
        raw_at = body.at if body.at is not None else body.subs
        if isinstance(raw_at, dict) and raw_at:
            payload["at"] = {str(k): str(v) for k, v in raw_at.items()}

        try:
            out = run_request(payload)
        except RavenCalcError as exc:
            if guard_ctx and callable(guard_ctx.get("on_abort")):
                guard_ctx["on_abort"]("ravencalc_validation_error")
            raise HTTPException(
                status_code=400,
                detail={"error": "ravencalc_error", "messages": list(getattr(exc, "detail", [str(exc)]))},
            ) from exc
        except Exception:
            if guard_ctx and callable(guard_ctx.get("on_abort")):
                guard_ctx["on_abort"]("ravencalc_error")
            raise

        if guard_ctx and callable(guard_ctx.get("on_commit")):
            usage = guard_ctx["on_commit"]()
            if usage is not None:
                out["usage"] = usage
        return out

    @router.post("/plot")
    def ravencalc_plot(
        body: RavenCalcPlotBody,
        request: Request,
        _rl: None = Depends(_default_rate_limit),
    ) -> dict[str, Any]:
        guard_ctx = guard_fn(request, "plot", body.idempotency_key or "") if guard_fn else None

        payload: dict[str, Any] = {
            "schema": body.schema_id or PLOT_SCHEMA_ID,
            "variable": body.variable,
            "x_min": body.x_min,
            "x_max": body.x_max,
            "samples": body.samples,
            "include_derivative": body.include_derivative,
        }
        if body.expression:
            payload["expression"] = body.expression
        if body.expressions:
            payload["expressions"] = body.expressions
        if body.assume:
            payload["assume"] = body.assume

        try:
            out = run_plot(payload)
        except RavenCalcError as exc:
            if guard_ctx and callable(guard_ctx.get("on_abort")):
                guard_ctx["on_abort"]("ravencalc_plot_error")
            raise HTTPException(
                status_code=400,
                detail={"error": "ravencalc_error", "messages": list(getattr(exc, "detail", [str(exc)]))},
            ) from exc
        except Exception:
            if guard_ctx and callable(guard_ctx.get("on_abort")):
                guard_ctx["on_abort"]("ravencalc_plot_error")
            raise

        if guard_ctx and callable(guard_ctx.get("on_commit")):
            usage = guard_ctx["on_commit"]()
            if usage is not None:
                out["usage"] = usage
        return out

    return router
