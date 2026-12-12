"""ASIC Mining Profitability, Break-Even Electricity, & Live Network Telemetry Engine.

Computes deterministic USD/day gross revenue, electricity spend, optional net-gain dev fee,
net cashflow per ASIC, and break-even power cost ($/kWh). Uses live public APIs when invoked
from CLI/R&D scheduler while falling back gracefully to verified offline snapshots.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[3]
REGISTRY_PATH = STACK_ROOT / "docs" / "mining" / "ASIC-HARDWARE-REGISTRY.json"

DEFAULT_NETWORK_BASELINE: dict[str, Any] = {
    "btc_usd": 48069.31,
    "network_hashrate_ehs": 964.8,
    "network_difficulty_t": 134.68,
    "block_reward_btc": 3.125,
    "sha256_hashprice_usd_per_th_day": 0.02244,
    "source": "verified_2026_12_12_snapshot",
}


def compute_sha256_hashprice(btc_usd: float, difficulty_t: float, block_reward_btc: float = 3.125) -> float:
    """Exact theoretical SHA-256 hashprice in USD per TH/s per day (excluding tx fee spikes)."""
    if btc_usd <= 0 or difficulty_t <= 0:
        return 0.0
    difficulty = difficulty_t * 1e12
    btc_per_th_day = (86400.0 * 1e12 * block_reward_btc) / (difficulty * (2**32))
    return round(btc_per_th_day * btc_usd, 6)


def fetch_live_sha256_telemetry(timeout: float = 4.0) -> dict[str, Any]:
    """Fetch public read-only BTC spot + Mempool.space difficulty & hashrate telemetry."""
    out = dict(DEFAULT_NETWORK_BASELINE)
    try:
        with urllib.request.urlopen("https://blockchain.info/ticker", timeout=timeout) as r:
            ticker = json.loads(r.read(65536).decode("utf-8"))
            if "USD" in ticker and "last" in ticker["USD"]:
                out["btc_usd"] = float(ticker["USD"]["last"])
        with urllib.request.urlopen("https://mempool.space/api/v1/mining/hashrate/1w", timeout=timeout) as r:
            mh = json.loads(r.read(262144).decode("utf-8"))
            if mh.get("currentHashrate"):
                out["network_hashrate_ehs"] = round(float(mh["currentHashrate"]) / 1e18, 2)
            if mh.get("currentDifficulty"):
                out["network_difficulty_t"] = round(float(mh["currentDifficulty"]) / 1e12, 2)
        out["sha256_hashprice_usd_per_th_day"] = compute_sha256_hashprice(
            out["btc_usd"], out["network_difficulty_t"], out["block_reward_btc"]
        )
        out["source"] = "live_public_blockchain_mempool"
    except Exception:
        out["source"] = "offline_verified_fallback"
    return out


def compute_miner_economics(
    *,
    hashrate_ths: float,
    power_w: float,
    electricity_usd_per_kwh: float = 0.05,
    hashprice_usd_per_th_day: float = 0.02244,
    devfee_bps: int = 0,
    hardware_cost_usd: float = 0.0,
) -> dict[str, Any]:
    """Calculate deterministic daily economics and break-even power tariff."""
    ths = max(0.0, float(hashrate_ths))
    watts = max(0.0, float(power_w))
    tariff = max(0.0, float(electricity_usd_per_kwh))
    hp = max(0.0, float(hashprice_usd_per_th_day))
    bps = max(0, min(1000, int(devfee_bps)))

    gross_day = ths * hp
    devfee_day = gross_day * (bps / 10_000.0)
    kwh_day = (watts / 1000.0) * 24.0
    power_cost_day = kwh_day * tariff
    net_day = gross_day - devfee_day - power_cost_day
    j_per_th = (watts / ths) if ths > 0 else 0.0

    # Break-even power cost where net_day == 0
    break_even = ((gross_day - devfee_day) / kwh_day) if kwh_day > 0 else 0.0
    roi_days = (hardware_cost_usd / net_day) if (hardware_cost_usd > 0 and net_day > 0) else None

    return {
        "hashrate_ths": round(ths, 2),
        "power_w": round(watts, 1),
        "efficiency_j_per_th": round(j_per_th, 2),
        "electricity_usd_per_kwh": round(tariff, 4),
        "hashprice_usd_per_th_day": round(hp, 6),
        "devfee_bps": bps,
        "gross_revenue_usd_day": round(gross_day, 4),
        "devfee_usd_day": round(devfee_day, 4),
        "power_cost_usd_day": round(power_cost_day, 4),
        "net_profit_usd_day": round(net_day, 4),
        "break_even_usd_per_kwh": round(break_even, 5),
        "hardware_roi_days": round(roi_days, 1) if roi_days is not None else None,
        "profitable": net_day > 0,
    }


def benchmark_profiles_summary(electricity_usd_per_kwh: float = 0.045, hashprice: float | None = None) -> list[dict[str, Any]]:
    """Evaluate flagship SHA-256 profiles (stock vs Symon tuned models) at target electricity cost."""
    hp = float(hashprice) if hashprice is not None else DEFAULT_NETWORK_BASELINE["sha256_hashprice_usd_per_th_day"]
    profiles = [
        {
            "id": "s19k_pro_stock",
            "label": "Antminer S19k Pro (Stock 23.0 J/TH)",
            "hashrate_ths": 120.0,
            "power_w": 2760.0,
            "hw_usd": 1100.0,
            "devfee_bps": 0,
        },
        {
            "id": "s19k_pro_symon_lp",
            "label": "Antminer S19k Pro (Symon Low-Power ~19.5 J/TH)",
            "hashrate_ths": 100.0,
            "power_w": 1950.0,
            "hw_usd": 1100.0,
            "devfee_bps": 0,  # Hard-disabled until customer opt-in + approval
        },
        {
            "id": "s19j_pro_symon",
            "label": "Antminer S19j / XC7010 (Symon Tuned ~25.5 J/TH)",
            "hashrate_ths": 96.0,
            "power_w": 2448.0,
            "hw_usd": 650.0,
            "devfee_bps": 0,
        },
        {
            "id": "whatsminer_m60s",
            "label": "Whatsminer M60S (Stock API-Managed ~18.5 J/TH)",
            "hashrate_ths": 186.0,
            "power_w": 3441.0,
            "hw_usd": 2450.0,
            "devfee_bps": 0,
        },
        {
            "id": "antminer_s21",
            "label": "Antminer S21 (API-Managed ~17.5 J/TH)",
            "hashrate_ths": 200.0,
            "power_w": 3500.0,
            "hw_usd": 2950.0,
            "devfee_bps": 0,
        },
        {
            "id": "bitaxe_gamma_601",
            "label": "Bitaxe Gamma 601 (~15.0 J/TH Home/Dev)",
            "hashrate_ths": 1.2,
            "power_w": 18.0,
            "hw_usd": 149.0,
            "devfee_bps": 0,
        },
    ]
    rows: list[dict[str, Any]] = []
    for p in profiles:
        econ = compute_miner_economics(
            hashrate_ths=p["hashrate_ths"],
            power_w=p["power_w"],
            electricity_usd_per_kwh=electricity_usd_per_kwh,
            hashprice_usd_per_th_day=hp,
            devfee_bps=p["devfee_bps"],
            hardware_cost_usd=p["hw_usd"],
        )
        rows.append({"id": p["id"], "label": p["label"], "hardware_cost_usd": p["hw_usd"], **econ})
    return rows
