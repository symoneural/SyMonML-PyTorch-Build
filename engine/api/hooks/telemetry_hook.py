"""
engine/api/hooks/telemetry_hook.py — Private Sysadmin RTX 5070 Ti Telemetry,
Capacity Advisories & Live Stack Port Scanner Hook.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

import torch

STACK_ROOT = Path(__file__).resolve().parents[3]
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "SymonTraining")))
ADVISORY_JSONL = TRAINING_ROOT / "learn_by_interaction/admin_alerts/hardware_advisory.jsonl"


def gpu_telemetry() -> dict:
    info: dict = {
        "hostname": socket.gethostname(),
        "cuda_available": torch.cuda.is_available(),
        "torch_version": torch.__version__,
    }
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        info["gpu_name"] = props.name
        info["vram_total_mb"] = round(props.total_memory / (1024**2), 1)
        info["torch_allocated_mb"] = round(torch.cuda.memory_allocated() / (1024**2), 1)
        info["torch_reserved_mb"] = round(torch.cuda.memory_reserved() / (1024**2), 1)

    # Query nvidia-smi for live system-wide VRAM, temperature, power, clocks, fan, utilization
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw,power.limit,clocks.sm,clocks.mem,fan.speed",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 7:
                used_mb = float(parts[1])
                total_mb = float(parts[2])
                info.update(
                    {
                        "gpu_name": parts[0],
                        "vram_used_mb": round(used_mb, 1),
                        "vram_total_mb": round(total_mb, 1),
                        "vram_used_pct": round((used_mb / max(total_mb, 1.0)) * 100.0, 1),
                        "gpu_util_pct": float(parts[3]),
                        "temp_c": float(parts[4]),
                        "power_w": float(parts[5]),
                        "power_limit_w": float(parts[6]),
                    }
                )
                if len(parts) >= 10:
                    try:
                        info["sm_clock_mhz"] = int(float(parts[7]))
                    except ValueError:
                        pass
                    try:
                        info["mem_clock_mhz"] = int(float(parts[8]))
                    except ValueError:
                        pass
                    try:
                        info["fan_pct"] = int(float(parts[9]))
                    except ValueError:
                        pass
    except Exception:
        pass
    return info


def host_compute_telemetry() -> dict:
    """Zero-dependency native Linux host telemetry (CPU load, RAM, SSD free, uptime)."""
    out: dict = {"cpu_cores": os.cpu_count() or 1}
    try:
        l1, l5, l15 = os.getloadavg()
        out["load_1m"] = round(l1, 2)
        out["load_5m"] = round(l5, 2)
        out["load_15m"] = round(l15, 2)
        out["cpu_load_pct"] = round(min(100.0, (l1 / max(1, out["cpu_cores"])) * 100.0), 1)
    except OSError:
        pass

    try:
        mem: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                toks = v.strip().split()
                if toks and toks[0].isdigit():
                    mem[k.strip()] = int(toks[0])
        total_kb = mem.get("MemTotal", 0)
        avail_kb = mem.get("MemAvailable", mem.get("MemFree", 0))
        if total_kb > 0:
            used_kb = max(0, total_kb - avail_kb)
            out["ram_total_gb"] = round(total_kb / (1024**2), 1)
            out["ram_used_gb"] = round(used_kb / (1024**2), 1)
            out["ram_used_pct"] = round((used_kb / total_kb) * 100.0, 1)
    except Exception:
        pass

    try:
        du = shutil.disk_usage(str(STACK_ROOT))
        out["disk_total_gb"] = round(du.total / (1024**3), 1)
        out["disk_free_gb"] = round(du.free / (1024**3), 1)
        out["disk_used_pct"] = round(((du.total - du.free) / max(1, du.total)) * 100.0, 1)
    except Exception:
        pass

    try:
        up_sec = float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
        out["uptime_hr"] = round(up_sec / 3600.0, 1)
    except Exception:
        pass

    return out


def read_advisories(limit: int = 20) -> list[dict]:
    if not ADVISORY_JSONL.is_file():
        return []
    lines = ADVISORY_JSONL.read_text(encoding="utf-8").splitlines()
    out: list[dict] = []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(out))


def scan_stack_ports() -> list[dict]:
    """Read every app's root PORT file inside ~/SymonStack and probe live TCP status."""
    entries: list[dict] = []
    if not STACK_ROOT.exists():
        return entries

    for port_file in sorted(STACK_ROOT.glob("**/PORT")):
        rel_parts = port_file.relative_to(STACK_ROOT).parts
        if len(rel_parts) > 4 or ".venv" in rel_parts or "SymonTraining" in rel_parts:
            continue
        rel_dir = str(port_file.parent.relative_to(STACK_ROOT))
        raw = port_file.read_text(encoding="utf-8").strip()
        if not raw.isdigit():
            continue
        port = int(raw)
        if rel_dir.startswith("portal"):
            role = "CLIENT"
        elif rel_dir.startswith("bridges"):
            role = "BRIDGE"
        elif rel_dir.startswith("engine"):
            role = "SERVER"
        else:
            role = "APP"

        up = False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                up = True
        except OSError:
            up = False

        url = f"http://127.0.0.1:{port}"
        if rel_dir == "bridges/symon-mcp":
            url = f"http://127.0.0.1:{port}/mcp"
        elif rel_dir == "engine/storage":
            url = "http://127.0.0.1:9001"
        elif rel_dir == "engine/api":
            url = f"http://127.0.0.1:{port}/docs"

        entries.append(
            {
                "app": rel_dir,
                "role": role,
                "port": port,
                "up": up,
                "url": url,
            }
        )
    return entries
