"""Public-safe FastAPI router (`/api/mining/*`) for Symon Mining Control."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from engine.app.mining import status as mining_status

router = APIRouter(tags=["mining"])


@router.get("/status")
def mining_status_route() -> dict[str, Any]:
    return {"ok": True, **mining_status()}
