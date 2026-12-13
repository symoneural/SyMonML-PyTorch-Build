"""Symon Mining Control (`engine.app.mining`) — First-party ASIC fleet monitoring,
profitability modeling, vendor API adapters, and triple-gated developer-fee engine.

Security boundaries:
- Strictly separated from live commercial billing SQLite databases and Symon 27B GPU VRAM.
- Never flashes physical miners or modifies firmware without explicit operator authorization.
- Developer-fee share redirection is hardcoded OFF (`effective_bps == 0`) pending explicit
  customer consent AND formal business approval.
"""
from __future__ import annotations

import os
from typing import Any

from . import adapters, devfee, fleet, profitability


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


__all__ = [
    "adapters",
    "devfee",
    "enabled",
    "fleet",
    "profitability",
    "status",
]
