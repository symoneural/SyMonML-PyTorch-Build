"""SQLite WAL Fleet Store, Firmware Registry Loader, and Scheduler Status Reader.

Strictly isolated in `/home/google/SymonBuilds/mining-systems/state/mining.sqlite3`
(overridable via `SYMON_MINING_STATE_DB`) — NEVER shares a connection or lock with live
customer billing databases in `engine/api/data/`.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from . import adapters, devfee, profitability

STACK_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STATE_DIR = Path(os.environ.get("SYMON_MINING_BUILD_ROOT", "/home/google/SymonBuilds/mining-systems")) / "state"
DEFAULT_DB_PATH = DEFAULT_STATE_DIR / "mining.sqlite3"
DOCS_MINING_DIR = STACK_ROOT / "docs" / "mining"
BUILD_REGISTRY_PATH = DOCS_MINING_DIR / "FIRMWARE-BUILD-REGISTRY.json"
HW_REGISTRY_PATH = DOCS_MINING_DIR / "ASIC-HARDWARE-REGISTRY.json"


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def get_db_path() -> Path:
    env_db = os.environ.get("SYMON_MINING_STATE_DB", "").strip()
    if env_db:
        return Path(env_db)
    return DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fleet_miners (
            id TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            host TEXT NOT NULL,
            protocol TEXT NOT NULL,
            port INTEGER NOT NULL,
            model TEXT NOT NULL,
            firmware_version TEXT NOT NULL,
            hashrate_ths REAL NOT NULL DEFAULT 0,
            power_w REAL NOT NULL DEFAULT 0,
            efficiency_j_per_th REAL NOT NULL DEFAULT 0,
            temp_max_c REAL NOT NULL DEFAULT 0,
            pool_url TEXT NOT NULL DEFAULT '',
            reachable INTEGER NOT NULL DEFAULT 0,
            simulated INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            last_seen_utc TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS miner_telemetry_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            miner_id TEXT NOT NULL,
            recorded_utc TEXT NOT NULL,
            hashrate_ths REAL NOT NULL,
            power_w REAL NOT NULL,
            temp_max_c REAL NOT NULL,
            reachable INTEGER NOT NULL
        );
        """
    )
    conn.commit()
    return conn


def list_fleet() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM fleet_miners ORDER BY simulated ASC, label ASC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def upsert_miner(
    *,
    miner_id: str,
    label: str,
    host: str,
    protocol: str = "auto",
    port: int | None = None,
    simulated: bool = False,
    telemetry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    validated_host = adapters.validate_miner_host(host)
    resolved_port = int(port) if port is not None else adapters.PROTOCOL_DEFAULTS.get(protocol, 4028)
    data = telemetry if telemetry is not None else (
        {} if simulated else adapters.probe_miner(validated_host, protocol=protocol, port=port)
    )
    now = _utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO fleet_miners (
                id, label, host, protocol, port, model, firmware_version,
                hashrate_ths, power_w, efficiency_j_per_th, temp_max_c,
                pool_url, reachable, simulated, last_error, last_seen_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                label=excluded.label,
                host=excluded.host,
                protocol=excluded.protocol,
                port=excluded.port,
                model=excluded.model,
                firmware_version=excluded.firmware_version,
                hashrate_ths=excluded.hashrate_ths,
                power_w=excluded.power_w,
                efficiency_j_per_th=excluded.efficiency_j_per_th,
                temp_max_c=excluded.temp_max_c,
                pool_url=excluded.pool_url,
                reachable=excluded.reachable,
                simulated=excluded.simulated,
                last_error=excluded.last_error,
                last_seen_utc=excluded.last_seen_utc
            """,
            (
                miner_id,
                label,
                validated_host,
                str(data.get("protocol") or protocol),
                int(data.get("port") or resolved_port),
                str(data.get("model") or "Pending Probe"),
                str(data.get("firmware_version") or "unknown"),
                float(data.get("hashrate_ths") or 0.0),
                float(data.get("power_w") or 0.0),
                float(data.get("efficiency_j_per_th") or 0.0),
                float(data.get("temp_max_c") or 0.0),
                str(data.get("pool_url") or ""),
                1 if data.get("reachable") else 0,
                1 if simulated else 0,
                str(data.get("error") or ""),
                now,
            ),
        )
        conn.execute(
            "INSERT INTO miner_telemetry_history (miner_id, recorded_utc, hashrate_ths, power_w, temp_max_c, reachable) VALUES (?, ?, ?, ?, ?, ?)",
            (
                miner_id,
                now,
                float(data.get("hashrate_ths") or 0.0),
                float(data.get("power_w") or 0.0),
                float(data.get("temp_max_c") or 0.0),
                1 if data.get("reachable") else 0,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM fleet_miners WHERE id=?", (miner_id,)).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def probe_existing_miner(miner_id: str) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM fleet_miners WHERE id=?", (miner_id,)).fetchone()
        if not row:
            return None
        record = dict(row)
    finally:
        conn.close()

    tele = adapters.probe_miner(record["host"], protocol=record["protocol"], port=record["port"])
    return upsert_miner(
        miner_id=record["id"],
        label=record["label"],
        host=record["host"],
        protocol=record["protocol"],
        port=record["port"],
        simulated=False,
        telemetry=tele,
    )


def remove_miner(miner_id: str) -> bool:
    conn = get_connection()
    try:
        cur = conn.execute("DELETE FROM fleet_miners WHERE id=?", (miner_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _load_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def scheduler_runtime_status() -> dict[str, Any]:
    state_dir = get_db_path().parent
    rt = _load_json_safe(state_dir / "runtime-status.json")
    ctl = _load_json_safe(state_dir / "control.json")
    return {
        "control": ctl or {"state": "uninitialized"},
        "runtime": rt,
    }


def admin_overview(electricity_usd_per_kwh: float = 0.045) -> dict[str, Any]:
    miners = list_fleet()
    build_reg = _load_json_safe(BUILD_REGISTRY_PATH)
    hw_reg = _load_json_safe(HW_REGISTRY_PATH)
    sched = scheduler_runtime_status()

    total_ths = sum(float(m.get("hashrate_ths") or 0.0) for m in miners)
    total_w = sum(float(m.get("power_w") or 0.0) for m in miners)
    reachable_count = sum(1 for m in miners if m.get("reachable"))
    devfee_sample = devfee.evaluate_devfee_policy(stock_j_per_th=23.0, symon_j_per_th=19.5)

    return {
        "ok": True,
        "generated_utc": _utc_now(),
        "network_baseline": profitability.DEFAULT_NETWORK_BASELINE,
        "fleet": {
            "count": len(miners),
            "reachable_count": reachable_count,
            "total_hashrate_ths": round(total_ths, 2),
            "total_power_w": round(total_w, 1),
            "fleet_efficiency_j_per_th": round(total_w / total_ths, 2) if total_ths > 0 else 0.0,
            "miners": miners,
        },
        "profitability_benchmarks": profitability.benchmark_profiles_summary(
            electricity_usd_per_kwh=electricity_usd_per_kwh
        ),
        "devfee_policy": {
            "commercial_fee_activated": devfee.COMMERCIAL_FEE_ACTIVATED,
            "proposed_bps": devfee.PROPOSED_DEVFEE_BPS,
            "saas_price_usd_month": devfee.CONTROL_SAAS_PRICE_USD_MINER_MONTH,
            "sample_s19k_net_gain_eval": devfee_sample,
        },
        "hardware_registry_count": len(hw_reg.get("miners", [])),
        "firmware_builds": build_reg,
        "scheduler": sched,
    }
