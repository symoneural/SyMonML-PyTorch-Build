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
import threading
import time
from pathlib import Path

try:
    import torch
except ImportError:
    torch = None  # type: ignore[assignment]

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
    cuda_avail = bool(torch is not None and torch.cuda.is_available())
    info: dict = {
        "hostname": socket.gethostname(),
        "cuda_available": cuda_avail,
        "torch_version": torch.__version__ if torch is not None else None,
        "cuda_version": getattr(torch.version, "cuda", None) if torch is not None else None,
        "compute_processes": [],
    }
    if cuda_avail and torch is not None:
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


_PUBLIC_GPU_FIELDS = (
    "name,driver_version,memory.used,memory.total,utilization.gpu,temperature.gpu,"
    "power.draw,power.limit,clocks.sm,clocks.mem,fan.speed,pcie.link.gen.current,pcie.link.width.current"
)
_PUBLIC_GPU_TTL_SEC = 2.0
_public_gpu_cache: dict = {"at": 0.0, "data": None}
_public_gpu_lock = threading.Lock()


def public_gpu_snapshot() -> dict:
    """Display-safe live GPU readout for public pages, cached for 2 s across all callers.

    Uses `nvidia-smi` only, so polling never creates a CUDA context in the API process. It omits
    identifying or internal data (GPU UUID, PCI bus id, hostname, process list).
    """
    with _public_gpu_lock:
        now = time.monotonic()
        if _public_gpu_cache["data"] is not None and now - _public_gpu_cache["at"] < _PUBLIC_GPU_TTL_SEC:
            return _public_gpu_cache["data"]
        data: dict = {"ok": False, "sampled_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            proc = subprocess.run(
                ["nvidia-smi", f"--query-gpu={_PUBLIC_GPU_FIELDS}", "--format=csv,noheader,nounits", "-i", "0"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            parts = [p.strip() for p in proc.stdout.strip().splitlines()[0].split(",")] if proc.returncode == 0 and proc.stdout.strip() else []
        except (OSError, subprocess.SubprocessError):
            parts = []
        if len(parts) >= 13:
            data.update(
                {
                    "ok": True,
                    "name": parts[0].replace("NVIDIA ", "").replace("GeForce ", ""),
                    "driver": parts[1],
                    "vram_used_mib": _parse_int(parts[2]),
                    "vram_total_mib": _parse_int(parts[3]),
                    "util_pct": _parse_int(parts[4]),
                    "temp_c": _parse_int(parts[5]),
                    "power_w": _parse_float(parts[6]),
                    "power_limit_w": _parse_float(parts[7]),
                    "sm_clock_mhz": _parse_int(parts[8]),
                    "mem_clock_mhz": _parse_int(parts[9]),
                    "fan_pct": _parse_int(parts[10]),
                    "pcie_gen": _parse_int(parts[11]),
                    "pcie_width": _parse_int(parts[12]),
                }
            )
        _public_gpu_cache.update({"at": now, "data": data})
        return data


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


_MOUNT_SPECS: tuple[tuple[str, str, str], ...] = (
    ("/MinIO", "/MinIO", "minio_s3_nvme_store"),
    ("/SymonCloud", "/SymonCloud", "personal_gdrive_bisync_cache"),
    ("/", "/", "os_root_nvme"),
    ("/home", "/home", "local_nvme_execution_tier"),
)
_WEIGHT_SUFFIXES = (".pt", ".bin", ".safetensors", ".gguf")
_WEIGHT_SKIP_DIRS = {".git", ".pytest_cache", "__pycache__"}


def _sanitize_storage_error(raw_err: str) -> str:
    txt = str(raw_err or "").strip()
    if not txt:
        return ""
    for forbidden in ("127.0.0.1", "localhost", ":9000", ":9001", "/home/google", "minio-data", "MINIO_ROOT", "accessKey", "secretKey"):
        if forbidden in txt:
            return "Checkpoint storage is currently unavailable."
    return txt[:240]


def physical_disks_usage(mount_specs: tuple[tuple[str, str, str], ...] | None = None) -> list[dict]:
    """Return physical filesystem measurements with explicit storage tier roles."""
    specs = mount_specs if mount_specs is not None else _MOUNT_SPECS
    drives: list[dict] = []
    for label, mount_path, role in specs:
        p = Path(mount_path)
        if not p.exists():
            continue
        try:
            du = shutil.disk_usage(p)
        except OSError:
            continue
        drives.append(
            {
                "label": label,
                "mountpoint": str(mount_path),
                "role": role,
                "total_gb": round(du.total / (1024**3), 1),
                "used_gb": round(du.used / (1024**3), 1),
                "free_gb": round(du.free / (1024**3), 1),
                "pct_used": round((du.used / du.total) * 100.0, 1) if du.total else 0.0,
            }
        )
    return drives


def _scan_training_weights_fast(training_root: Path, live_keys: set[str]) -> dict:
    """Summarize local weight files vs live MinIO keys without reading multi-GB file bytes."""
    if not training_root.is_dir():
        return {
            "total_count": 0,
            "total_bytes": 0,
            "total_gib": 0.0,
            "not_in_live_minio_count": 0,
            "not_in_live_minio_bytes": 0,
            "not_in_live_minio_gib": 0.0,
            "sample_missing_keys": [],
        }

    total_count = 0
    total_bytes = 0
    missing_count = 0
    missing_bytes = 0
    missing_samples: list[str] = []

    for cur, dirs, files in os.walk(training_root):
        dirs[:] = sorted(d for d in dirs if d not in _WEIGHT_SKIP_DIRS and not d.startswith(".venv"))
        for fname in sorted(files):
            if not fname.endswith(_WEIGHT_SUFFIXES):
                continue
            full = Path(cur) / fname
            try:
                sz = full.stat().st_size
            except OSError:
                continue
            rel = str(full.relative_to(training_root))
            total_count += 1
            total_bytes += sz
            if rel not in live_keys:
                missing_count += 1
                missing_bytes += sz
                if len(missing_samples) < 10:
                    missing_samples.append(rel)

    return {
        "total_count": total_count,
        "total_bytes": total_bytes,
        "total_gib": round(total_bytes / (1024**3), 2),
        "not_in_live_minio_count": missing_count,
        "not_in_live_minio_bytes": missing_bytes,
        "not_in_live_minio_gib": round(missing_bytes / (1024**3), 2),
        "sample_missing_keys": missing_samples,
    }


def storage_overview(
    *,
    artifacts_result: dict | None = None,
    list_artifacts_fn=None,
    backup_manager=None,
    training_root: Path | None = None,
    stranded_dir: Path | None = None,
    catalog_path: Path | None = None,
    bisync_log_path: Path | None = None,
    signed_dir: Path | None = None,
    include_bisync_tail: bool = True,
) -> dict:
    """Build unified authoritative storage breakdown separating disks, MinIO, backups, and SymonCloud."""
    from shared.storage.minio_cli import list_artifacts as default_list_artifacts
    from shared.storage.minio_recovery import inspect_stranded_store_summary

    disks = physical_disks_usage()
    disk_by_label = {d["label"]: d for d in disks}

    raw = artifacts_result
    if raw is None:
        fn = list_artifacts_fn if list_artifacts_fn is not None else default_list_artifacts
        try:
            raw = fn()
        except Exception as exc:
            raw = {"ok": False, "bucket": "local/symon-model-training", "error": str(exc), "items": []}

    raw_bucket = str(raw.get("bucket") or "local/symon-model-training")
    if "/" in raw_bucket:
        alias_name, bucket_name = raw_bucket.split("/", 1)
    else:
        alias_name, bucket_name = "local", raw_bucket

    live_items = raw.get("items") or []
    live_bytes = sum(int(it.get("size_bytes") or 0) for it in live_items)
    live_keys = {str(it.get("key") or "").lstrip("/") for it in live_items if it.get("key")}

    live_root = Path(os.environ.get("SYMON_LIVE_ROOT", "/home/google/SymonStack"))
    eff_training = Path(
        training_root
        or os.environ.get("SYMON_TRAINING_ROOT")
        or (live_root / "training" if (live_root / "training").is_dir() else TRAINING_ROOT)
    )
    eff_stranded = Path(stranded_dir or os.environ.get("SYMON_STRANDED_MINIO_DIR") or (live_root / "engine/storage/minio-data"))
    eff_catalog = Path(catalog_path or os.environ.get("SYMON_SYMONCLOUD_CATALOG", "/home/google/SymonBuilds/.symoncloud-catalog.json"))
    eff_signed = Path(signed_dir or os.environ.get("SYMON_SIGNED_DIR", "/home/google/SymonBuilds/signed"))
    eff_bisync = Path(bisync_log_path or os.environ.get("SYMON_BISYNC_LOG", "/SymonCloud/cache/rclone/move-bisync.log"))

    stranded_raw = inspect_stranded_store_summary(eff_stranded, bucket=bucket_name)
    weights_summary = _scan_training_weights_fast(eff_training, live_keys)

    signed_ipas: list[dict] = []
    if eff_signed.is_dir():
        for fp in sorted(eff_signed.glob("*.ipa")):
            try:
                signed_ipas.append({"name": fp.name, "bytes": fp.stat().st_size})
            except OSError:
                continue

    backups_summary: dict = {
        "snapshot_count": 0,
        "latest_snapshot_id": "",
        "latest_created_utc": "",
        "live_database_count": 0,
        "total_snapshot_bytes": 0,
        "scheduler_running": False,
    }
    if backup_manager is not None:
        try:
            bk = backup_manager.list_backups()
            snaps = bk.get("snapshots") or []
            latest = snaps[0] if snaps else {}
            total_bk_bytes = sum(
                int(db.get("size_bytes") or 0)
                for snap in snaps
                for db in (snap.get("databases") or [])
            )
            backups_summary = {
                "snapshot_count": int(bk.get("snapshot_count") or len(snaps)),
                "latest_snapshot_id": str(latest.get("snapshot_id") or ""),
                "latest_created_utc": str(latest.get("created_utc") or ""),
                "live_database_count": len(bk.get("live_databases") or []),
                "total_snapshot_bytes": total_bk_bytes,
                "scheduler_running": bool(bk.get("scheduler_running", False)),
            }
        except Exception:
            pass

    cloud_cat: dict = {}
    if eff_catalog.is_file():
        try:
            parsed = json.loads(eff_catalog.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                cloud_cat = parsed
        except Exception:
            pass
    catalog_artifacts = cloud_cat.get("artifacts") or []
    catalog_bytes = sum(int(a.get("size_bytes") or a.get("bytes") or 0) for a in catalog_artifacts if isinstance(a, dict))

    rclone_tail = ""
    if include_bisync_tail and eff_bisync.is_file():
        try:
            rclone_tail = "\n".join(eff_bisync.read_text(encoding="utf-8", errors="replace").splitlines()[-5:])
        except Exception:
            pass

    cloud_disk = disk_by_label.get("/SymonCloud")
    return {
        "physical_disks": disks,
        "minio_bucket": {
            "ok": bool(raw.get("ok")),
            "alias": alias_name,
            "bucket": bucket_name,
            "mountpoint": "/MinIO",
            "object_count": len(live_items),
            "total_bytes": live_bytes,
            "total_gib": round(live_bytes / (1024**3), 2),
            "error": "" if raw.get("ok") else _sanitize_storage_error(str(raw.get("error") or "Checkpoint storage is currently unavailable.")),
            "stranded_precutover_store": {
                "exists": bool(stranded_raw.get("exists")),
                "store_id": "pre_cutover_local_backup",
                "bucket": bucket_name,
                "xl_meta_objects": int(stranded_raw.get("xl_meta_objects") or 0),
                "total_bytes": int(stranded_raw.get("logical_or_tree_bytes") or 0),
                "total_gib": float(stranded_raw.get("logical_or_tree_gib") or 0.0),
                "status": str(stranded_raw.get("status") or "absent"),
            },
        },
        "unsynchronized_artifacts": {
            "training_weights": weights_summary,
            "staged_signed_ipas": signed_ipas,
        },
        "backups": backups_summary,
        "symoncloud": {
            "dev_storage": {
                "remote": "symoncloud:SymonDev/",
                "catalog_count": len(catalog_artifacts),
                "total_bytes": catalog_bytes,
                "total_gib": round(catalog_bytes / (1024**3), 2),
                "updated_utc": str(cloud_cat.get("updated_utc") or ""),
            },
            "personal_gdrive_bisync": {
                "mountpoint": "/SymonCloud",
                "separate_from_minio_and_dev": True,
                "free_gb": cloud_disk.get("free_gb") if cloud_disk else None,
                "pct_used": cloud_disk.get("pct_used") if cloud_disk else None,
                "log_tail": rclone_tail,
            },
        },
    }
