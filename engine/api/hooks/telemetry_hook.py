"""
engine/api/hooks/telemetry_hook.py — Private Sysadmin RTX 5070 Ti Telemetry,
Capacity Advisories & Live Stack Port Scanner Hook.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
from pathlib import Path

import torch

STACK_ROOT = Path(__file__).resolve().parents[3]
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))
ADVISORY_JSONL = TRAINING_ROOT / "symon-322m-instruct/align/admin_alerts/hardware_advisory.jsonl"


def _parse_float(val: str) -> float | None:
    s = str(val or "").strip()
    if not s or s.lower() in ("[n/a]", "n/a", "[not supported]"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_int(val: str) -> int | None:
    f = _parse_float(val)
    return int(round(f)) if f is not None else None


def gpu_telemetry() -> dict:
    info: dict = {
        "hostname": socket.gethostname(),
        "cuda_available": torch.cuda.is_available(),
        "torch_version": torch.__version__,
        "cuda_version": getattr(torch.version, "cuda", None),
        "compute_processes": [],
    }
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        info["gpu_name"] = props.name
        info["sm_count"] = getattr(props, "multi_processor_count", None)
        info["compute_capability"] = f"{props.major}.{props.minor}"
        info["vram_total_mb"] = round(props.total_memory / (1024**2), 1)
        info["torch_allocated_mb"] = round(torch.cuda.memory_allocated() / (1024**2), 1)
        info["torch_reserved_mb"] = round(torch.cuda.memory_reserved() / (1024**2), 1)

    # Query nvidia-smi for full live hardware specs, thermals, clocks, PCIe link & VRAM
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,uuid,pci.bus_id,driver_version,memory.used,memory.total,memory.free,"
                "utilization.gpu,utilization.memory,temperature.gpu,power.draw,power.limit,"
                "clocks.sm,clocks.mem,clocks.gr,fan.speed,pcie.link.gen.current,pcie.link.width.current",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 12:
                used_mb = _parse_float(parts[4]) or 0.0
                total_mb = _parse_float(parts[5]) or 1.0
                free_mb = _parse_float(parts[6])
                info.update(
                    {
                        "gpu_name": parts[0],
                        "gpu_uuid": parts[1],
                        "pci_bus_id": parts[2],
                        "driver_version": parts[3],
                        "vram_used_mb": round(used_mb, 1),
                        "vram_total_mb": round(total_mb, 1),
                        "vram_free_mb": round(free_mb, 1) if free_mb is not None else round(max(0.0, total_mb - used_mb), 1),
                        "vram_used_pct": round((used_mb / max(total_mb, 1.0)) * 100.0, 1),
                        "gpu_util_pct": _parse_float(parts[7]),
                        "mem_util_pct": _parse_float(parts[8]),
                        "temp_c": _parse_float(parts[9]),
                        "power_w": _parse_float(parts[10]),
                        "power_limit_w": _parse_float(parts[11]),
                    }
                )
                if len(parts) >= 18:
                    info["sm_clock_mhz"] = _parse_int(parts[12])
                    info["mem_clock_mhz"] = _parse_int(parts[13])
                    info["graphics_clock_mhz"] = _parse_int(parts[14])
                    info["fan_pct"] = _parse_int(parts[15])
                    info["pcie_gen"] = _parse_int(parts[16])
                    info["pcie_width"] = _parse_int(parts[17])
    except Exception:
        pass

    # Query active CUDA compute processes per PID for live GPU usage attribution
    try:
        p_apps = subprocess.run(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,process_name,used_memory",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if p_apps.returncode == 0 and p_apps.stdout.strip():
            procs = []
            for ln in p_apps.stdout.strip().splitlines():
                cols = [c.strip() for c in ln.split(",")]
                if len(cols) >= 3 and cols[0].isdigit():
                    procs.append(
                        {
                            "pid": int(cols[0]),
                            "process_name": cols[1],
                            "used_memory_mb": _parse_float(cols[2]) or 0.0,
                        }
                    )
            info["compute_processes"] = procs
    except Exception:
        pass

    # Capture literal `nvidia-smi` terminal output for live UI `watch nvidia-smi` display
    try:
        p_raw = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=3, check=False)
        if p_raw.returncode == 0 and p_raw.stdout.strip():
            info["nvidia_smi_raw"] = p_raw.stdout.rstrip()
    except Exception:
        pass

    return _attach_mobile_gpu_aliases(info)


def _attach_mobile_gpu_aliases(info: dict) -> dict:
    """Populate canonical mobile/TV keys alongside legacy Web telemetry keys."""
    info["available"] = bool(info.get("cuda_available") or info.get("vram_total_mb") is not None)
    for dst, src in (
        ("name", "gpu_name"),
        ("utilization_pct", "gpu_util_pct"),
        ("memory_used_mb", "vram_used_mb"),
        ("memory_total_mb", "vram_total_mb"),
        ("temperature_c", "temp_c"),
        ("power_draw_w", "power_w"),
    ):
        if info.get(src) is not None:
            info[dst] = info[src]
    return info


def host_compute_telemetry() -> dict:
    """Zero-dependency native Linux host telemetry (CPU model, load, RAM/Swap, SSD, kernel, uptime)."""
    out: dict = {
        "hostname": socket.gethostname(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "cpu_cores": os.cpu_count() or 1,
    }
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name") and ":" in line:
                out["cpu_model"] = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass

    try:
        l1, l5, l15 = os.getloadavg()
        out["load_1m"] = round(l1, 2)
        out["load_5m"] = round(l5, 2)
        out["load_15m"] = round(l15, 2)
        out["cpu_load_pct"] = round(min(100.0, (l1 / max(1, out["cpu_cores"])) * 100.0), 1)
        out["cpu_percent"] = out["cpu_load_pct"]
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
            out["ram_available_gb"] = round(avail_kb / (1024**2), 1)
            out["ram_used_pct"] = round((used_kb / total_kb) * 100.0, 1)
        swap_total_kb = mem.get("SwapTotal", 0)
        swap_free_kb = mem.get("SwapFree", 0)
        out["swap_total_gb"] = round(swap_total_kb / (1024**2), 1)
        out["swap_used_gb"] = round(max(0, swap_total_kb - swap_free_kb) / (1024**2), 1)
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
        if len(rel_parts) > 4 or ".venv" in rel_parts or "training" in rel_parts:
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
        if rel_dir in ("bridges/mcp-outputs/symon-mcp", "bridges/symon-mcp"):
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
