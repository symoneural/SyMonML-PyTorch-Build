"""Public-safe summary route (`/api/mining/*`) for Symon Mining Control.

Admin LAN probing and fleet mutation live behind `require_logged_in_admin`
on `/api/admin/mining/*` inside `engine/api/app.py`.
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter

from . import devfee, fleet, profitability

router = APIRouter(tags=["mining"])


def enabled() -> bool:
    return os.environ.get("SYMONEURAL_MINING_ENABLED", "1").strip() not in ("0", "false", "no")


def status() -> dict[str, Any]:
    """Non-sensitive public capability summary (no LAN IPs, paths, or pool credentials)."""
    build_reg = fleet._load_json_safe(fleet.BUILD_REGISTRY_PATH)
    hw_reg = fleet._load_json_safe(fleet.HW_REGISTRY_PATH)
    return {
        "id": "mining",
        "name": "Symon Mining Control & OS",
        "enabled": enabled(),
        "ready": True,
        "commercial_devfee_activated": devfee.COMMERCIAL_FEE_ACTIVATED,
        "supported_protocols": ["cgminer_tcp", "whatsminer_tcp", "braiins_rest", "bitaxe_axeos"],
        "hardware_targets_cataloged": len(hw_reg.get("miners", [])),
        "firmware_artifacts_staged": len(build_reg.get("artifacts", [])),
        "network_baseline": {
            "sha256_hashprice_usd_per_th_day": profitability.DEFAULT_NETWORK_BASELINE["sha256_hashprice_usd_per_th_day"],
            "btc_usd": profitability.DEFAULT_NETWORK_BASELINE["btc_usd"],
        },
    }


@router.get("/status")
def mining_status() -> dict[str, Any]:
    return {"ok": True, **status()}
