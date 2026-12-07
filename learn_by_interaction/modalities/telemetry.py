"""
learn_by_interaction/modalities/telemetry.py — Native User-Device Telemetry Adapter
====================================================================================
Collects live, privacy-local hardware & environment telemetry directly from the
user's Linux device using Python stdlib + `nvidia-smi` (zero extra pip packages!):
  - Local time & hostname / OS / desktop session
  - CPU load average & core count
  - System RAM used / total
  - Disk free / total
  - GPU name, utilization %, temperature C, power W, VRAM used / total
  - Battery % & charging status (when running on a laptop / mobile edge device)

Used in two ways:
  1. Compact `[Device Context: ...]` prompt prefix when `--telemetry` or `/telemetry`
     is active so the model stays situationally aware.
  2. Structured JSON snapshot archived in `sessions/interactions.jsonl` and checked
     privately by `capacity_monitor.py` for sysadmin upgrade advisories.
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
from datetime import datetime
from pathlib import Path


def _read_meminfo_gb() -> tuple[float, float] | None:
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None
    vals: dict[str, int] = {}
    for line in meminfo.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].rstrip(":") in {"MemTotal", "MemAvailable"}:
            vals[parts[0].rstrip(":")] = int(parts[1])  # kB
    if "MemTotal" in vals and "MemAvailable" in vals:
        total = vals["MemTotal"] / (1024**2)
        used = (vals["MemTotal"] - vals["MemAvailable"]) / (1024**2)
        return round(used, 2), round(total, 2)
    return None


def _read_gpu_telemetry() -> dict | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,temperature.gpu,power.draw,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3,
        ).strip().splitlines()[0]
        parts = [p.strip() for p in out.split(",")]
        if len(parts) >= 6:
            return {
                "name": parts[0],
                "util_pct": int(float(parts[1])),
                "temp_c": int(float(parts[2])),
                "power_w": round(float(parts[3]), 1),
                "vram_used_mib": int(float(parts[4])),
                "vram_total_mib": int(float(parts[5])),
            }
    except Exception:
        return None
    return None


def _read_battery() -> dict | None:
    ps_dir = Path("/sys/class/power_supply")
    if not ps_dir.exists():
        return None
    for bat in sorted(ps_dir.glob("BAT*")):
        cap_f = bat / "capacity"
        stat_f = bat / "status"
        if cap_f.exists():
            return {
                "percent": int(cap_f.read_text(encoding="utf-8").strip()),
                "status": stat_f.read_text(encoding="utf-8").strip() if stat_f.exists() else "Unknown",
            }
    return None


def collect_device_telemetry(disk_path: Path | str = ".") -> dict:
    """Capture a complete structured snapshot of the user's current device state."""
    now = datetime.now().astimezone()
    du = shutil.disk_usage(disk_path)
    mem = _read_meminfo_gb()
    load_1m = round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else None

    return {
        "local_time": now.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "hostname": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP") or ("headless" if not os.environ.get("DISPLAY") else "X11"),
        "cpu_cores": os.cpu_count(),
        "cpu_load_1m": load_1m,
        "ram_used_gb": mem[0] if mem else None,
        "ram_total_gb": mem[1] if mem else None,
        "disk_free_gb": round(du.free / (1024**3), 1),
        "disk_total_gb": round(du.total / (1024**3), 1),
        "gpu": _read_gpu_telemetry(),
        "battery": _read_battery(),
    }


def format_telemetry_context(telemetry: dict) -> str:
    """Format telemetry into a compact single-line context tag for the model prompt."""
    pieces = [f"time={telemetry['local_time']}"]
    if telemetry.get("ram_used_gb") is not None:
        pieces.append(f"ram={telemetry['ram_used_gb']}/{telemetry['ram_total_gb']}GB")
    if telemetry.get("cpu_load_1m") is not None:
        pieces.append(f"load={telemetry['cpu_load_1m']}/{telemetry['cpu_cores']}c")
    gpu = telemetry.get("gpu")
    if gpu:
        pieces.append(
            f"gpu={gpu['name']}({gpu['util_pct']}%,{gpu['temp_c']}C,{gpu['vram_used_mib']}/{gpu['vram_total_mib']}MiB)"
        )
    bat = telemetry.get("battery")
    if bat:
        pieces.append(f"battery={bat['percent']}%({bat['status']})")
    pieces.append(f"disk_free={telemetry['disk_free_gb']}GB")
    return "[Device Telemetry: " + " | ".join(pieces) + "]"
