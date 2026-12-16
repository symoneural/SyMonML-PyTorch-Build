"""Read-only filesystem and process discovery for SymonTraining monitoring."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from engine.api.hooks.training_catalog import (
    LOGS_DIR,
    RUNS_ROOT_REL,
    STACK_ROOT,
    TARGET_RUN_HOURS,
    TRAINING_ROOT,
    _build_job_catalog,
    _resolve_python,
    parse_training_metrics,
    public_catalog,
)

_TRAINER_CMD_MARKERS = (
    "finetune_symon27b.py",
    "benchmark_symon27b.py",
    "run_coder_rung.py",
    "ladder/run_coder_",
    "repro_sft.py",
    "train_sft.py",
    "train_dpo.py",
    "train_bin.py",
    "transformer_322m.py",
    "symon_watchdog.py",
    "run_coder_sft.sh",
    "run_instruct_4k.sh",
    "labs/long_context/run.sh",
    "align/dpo/run.sh",
    "run_2day_pipeline.sh",
    "run_overnight_chat.sh",
    "run_sft_full.sh",
    "run_15k.sh",
    "run_10k.sh",
    "run_8k.sh",
    "symon_model_ops.sh",
    "03_train.sh",
    "tiny_shakespeare/train.py",
    "tinystories/",
)
_TRAINER_IGNORED_MARKERS = ("grep ", "ps -eo", "unittest", "pytest", "flask_app.py", "uvicorn ", "llama-server")


def read_watchdog_status() -> dict[str, Any] | None:
    wp = TRAINING_ROOT / "watchdog_status.json"
    if not wp.is_file():
        return None
    try:
        data = json.loads(wp.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def registry_models() -> list[dict[str, Any]]:
    reg_path = TRAINING_ROOT / "registry.json"
    if not reg_path.is_file():
        return []
    try:
        return [m for m in (json.loads(reg_path.read_text(encoding="utf-8")).get("models") or []) if m.get("id")]
    except Exception:
        return []


def model_display_name(model_id: str) -> str:
    for m in registry_models():
        if str(m.get("id")) == model_id:
            return str(m.get("name") or model_id)
    return model_id


def infer_model_id_from_cmd(
    cmd: str,
    known_ids: list[str],
    wd: dict[str, Any] | None = None,
) -> str:
    cmd_l = (cmd or "").lower()
    for mid in known_ids:
        mid_l = mid.lower()
        if (
            f"/{mid_l}/" in cmd_l
            or f"scripts/{mid_l}/" in cmd_l
            or f"--model-id {mid_l}" in cmd_l
            or cmd_l.endswith(mid_l)
        ):
            return mid
    if any(tok in cmd_l for tok in ("run_coder_rung.py", "coder_ladder", "symon-coder-", "symon-14b-coder")):
        return "symon-14b-coder"
    if ("symon_watchdog.py" in cmd_l or not cmd_l) and wd:
        pipe_l = str(wd.get("pipeline") or "").lower()
        stage_l = str(wd.get("current_stage") or "").lower()
        if "coder_ladder" in pipe_l or "symon_coder_" in stage_l or "symon_14b_coder" in stage_l:
            return "symon-14b-coder"
        for mid in known_ids:
            slug_u = mid.lower().replace("-", "_")
            if slug_u in stage_l or slug_u in pipe_l:
                return mid
    return "symon-322m-instruct"


def discover_datasets() -> list[dict[str, Any]]:
    datasets: list[dict[str, Any]] = []
    if not TRAINING_ROOT.is_dir():
        return datasets
    for meta_file in sorted(TRAINING_ROOT.rglob("meta.json")):
        if ".venv" in meta_file.parts or ".git" in meta_file.parts:
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        ds_dir = meta_file.parent
        train_bin = ds_dir / "train.bin"
        val_bin = ds_dir / "val.bin"
        datasets.append(
            {
                "name": str(ds_dir.parent.relative_to(TRAINING_ROOT)),
                "path": str(ds_dir.relative_to(TRAINING_ROOT)),
                "train_tokens": meta.get("train_tokens"),
                "val_tokens": meta.get("val_tokens"),
                "vocab_size": meta.get("vocab_size"),
                "train_mb": round(train_bin.stat().st_size / (1024**2), 1) if train_bin.is_file() else 0.0,
                "val_mb": round(val_bin.stat().st_size / (1024**2), 1) if val_bin.is_file() else 0.0,
            }
        )
    return datasets


def discover_runs() -> list[dict[str, Any]]:
    """Inspect training scopes for checkpoints and run_summary.json / result.json metrics."""
    runs: list[dict[str, Any]] = []
    if not TRAINING_ROOT.is_dir():
        return runs
    for ckpt_dir in sorted(TRAINING_ROOT.rglob("checkpoints")):
        if not ckpt_dir.is_dir() or ".venv" in ckpt_dir.parts or ".git" in ckpt_dir.parts:
            continue
        scope_dir = ckpt_dir.parent
        rel_dir = str(scope_dir.relative_to(TRAINING_ROOT))
        rel_parts = rel_dir.split("/")
        model_id = rel_parts[0] if rel_parts[0].startswith("symon-") else "symon-322m-instruct"
        files = []
        for pt in sorted(ckpt_dir.glob("*.pt")):
            st = pt.stat()
            files.append(
                {
                    "name": pt.name,
                    "path": str(pt),
                    "rel_path": str(pt.relative_to(TRAINING_ROOT)),
                    "size_mb": round(st.st_size / (1024**2), 1),
                    "updated_utc": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                }
            )
        summary: dict[str, Any] | None = None
        sum_path = ckpt_dir / "run_summary.json"
        if sum_path.is_file():
            try:
                raw = json.loads(sum_path.read_text(encoding="utf-8"))
                summary = {
                    "final_step": raw.get("final_step"),
                    "tokens_seen": raw.get("tokens_seen"),
                    "best_val_loss": raw.get("best_val_loss"),
                    "peak_alloc_gb": raw.get("peak_alloc_gb"),
                    "reserved_gb": raw.get("reserved_gb"),
                }
            except Exception:
                summary = None
        elif (scope_dir / "result.json").is_file():
            try:
                raw = json.loads((scope_dir / "result.json").read_text(encoding="utf-8"))
                summary = {
                    "status": raw.get("status"),
                    "final_step": raw.get("last_step"),
                    "best_val_loss": raw.get("best_val_loss"),
                    "stop_reason": raw.get("stop_reason"),
                    "elapsed_sec": raw.get("elapsed_sec"),
                }
            except Exception:
                summary = None
        runs.append(
            {
                "track": rel_dir,
                "model_id": model_id,
                "stage": "/".join(rel_parts[1:]) if len(rel_parts) > 1 else rel_dir,
                "rel_dir": rel_dir,
                "checkpoints": files,
                "summary": summary,
            }
        )
    return runs


def discover_engines() -> list[dict[str, Any]]:
    """List shared training engines under engine/training/."""
    engines_dir = STACK_ROOT / "engine" / "training"
    if not engines_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for sub in sorted(engines_dir.iterdir()):
        if not sub.is_dir() or sub.name.startswith(".") or sub.name == "__pycache__":
            continue
        scripts = sorted(p.name for p in sub.iterdir() if p.is_file() and p.suffix in (".py", ".sh", ".md"))
        out.append(
            {
                "id": sub.name,
                "rel_dir": f"engine/training/{sub.name}",
                "has_readme": (sub / "README.md").is_file(),
                "files": scripts,
            }
        )
    return out


def discover_models() -> list[dict[str, Any]]:
    """Read training/registry.json and enrich each Symon model tier with live disk state."""
    reg_path = TRAINING_ROOT / "registry.json"
    if not reg_path.is_file():
        return []
    try:
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
        raw_models = list(reg.get("models") or [])
    except Exception:
        return []

    runs = discover_runs()
    catalog = public_catalog()
    out: list[dict[str, Any]] = []
    for entry in raw_models:
        mid = str(entry.get("id") or "")
        if not mid:
            continue
        mdir = TRAINING_ROOT / mid
        subdirs = sorted(
            d.name for d in mdir.iterdir() if d.is_dir() and not d.name.startswith(".")
        ) if mdir.is_dir() else []
        model_runs = [r for r in runs if r.get("model_id") == mid]
        ckpt_count = sum(len(r.get("checkpoints") or []) for r in model_runs)
        job_ids = [j["id"] for j in catalog if j.get("model_id") == mid]
        stages = sorted({j["stage"] for j in catalog if j.get("model_id") == mid and j.get("stage")})
        latest_sft = None
        if mid == "symon-322m-instruct":
            runs_dir = TRAINING_ROOT / RUNS_ROOT_REL
            if runs_dir.is_dir():
                r_candidates = [
                    d for d in runs_dir.iterdir()
                    if d.is_dir() and (d / "result.json").is_file()
                ]
                if r_candidates:
                    r_candidates.sort(key=lambda d: d.stat().st_mtime, reverse=True)
                    top = r_candidates[0]
                    try:
                        rj = json.loads((top / "result.json").read_text(encoding="utf-8"))
                        latest_sft = {
                            "run_name": top.name,
                            "rel_dir": str(top.relative_to(TRAINING_ROOT)),
                            "status": rj.get("status"),
                            "last_step": rj.get("last_step"),
                            "best_val_loss": rj.get("best_val_loss"),
                            "best_eval_step": rj.get("best_eval_step"),
                            "stop_reason": rj.get("stop_reason"),
                        }
                    except Exception:
                        latest_sft = None
        held_out_eval = None
        export_manifest = None
        ho_p = mdir / "runs" / "held_out_eval.json"
        ex_p = mdir / "exports" / "export_manifest.json"
        if ho_p.is_file():
            try:
                held_out_eval = json.loads(ho_p.read_text(encoding="utf-8"))
            except Exception:
                held_out_eval = None
        if ex_p.is_file():
            try:
                export_manifest = json.loads(ex_p.read_text(encoding="utf-8"))
            except Exception:
                export_manifest = None
        export_count = len(list((mdir / "exports").glob("*.safetensors"))) if (mdir / "exports").is_dir() else 0
        model_script_dir = STACK_ROOT / "scripts" / mid
        legacy_scripts = sorted(p.name for p in model_script_dir.glob("*.sh")) if model_script_dir.is_dir() else []
        ops_wrapper = STACK_ROOT / "scripts" / "symon_model_ops.sh"
        if legacy_scripts:
            scripts_dir_rel = f"scripts/{mid}"
            scripts_list = legacy_scripts
        elif ops_wrapper.is_file():
            scripts_dir_rel = "scripts"
            scripts_list = [f"symon_model_ops.sh {mid} {op}" for op in ("setup", "prep", "train", "eval", "export")]
        else:
            scripts_dir_rel = f"scripts/{mid}"
            scripts_list = []

        doc_candidates = (f"docs/{mid}.md", f"training/{mid}/README.md")
        resolved_doc_path = next((rel for rel in doc_candidates if (STACK_ROOT / rel).is_file()), "")

        out.append(
            {
                "lineup": entry.get("lineup") or "llm",
                "group": entry.get("group") or entry.get("lineup") or "llm",
                **entry,
                "rel_dir": f"training/{mid}",
                "exists_on_disk": mdir.is_dir(),
                "has_readme": (mdir / "README.md").is_file(),
                "has_recipe": (mdir / "recipe.json").is_file(),
                "scripts_dir": scripts_dir_rel,
                "scripts": scripts_list,
                "doc_path": resolved_doc_path,
                "has_doc": bool(resolved_doc_path),
                "subdirs": subdirs,
                "checkpoint_count": ckpt_count,
                "export_count": export_count,
                "held_out_eval": held_out_eval,
                "export_manifest": export_manifest,
                "runnable": len(job_ids) > 0,
                "job_ids": job_ids,
                "stages": stages,
                "latest_sft": latest_sft,
            }
        )
    return out


def discover_live_os_trainers() -> list[dict[str, Any]]:
    """Detect live terminal/systemd/background training processes on the host via `ps`."""
    try:
        proc = subprocess.run(
            ["ps", "-eo", "pid,ppid,etimes,pcpu,pmem,stat,args"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0:
            return []
    except Exception:
        return []

    known_ids = [str(m.get("id")) for m in registry_models()]
    wd = read_watchdog_status()
    active: list[dict[str, Any]] = []
    for ln in (proc.stdout or "").splitlines()[1:]:
        line = ln.strip()
        if not line:
            continue
        parts = line.split(None, 6)
        if len(parts) < 7 or not parts[0].isdigit():
            continue
        pid_s, ppid_s, elap_s, cpu_s, mem_s, stat, cmd = parts
        if any(bad in cmd for bad in _TRAINER_IGNORED_MARKERS):
            continue
        if not any(mk in cmd for mk in _TRAINER_CMD_MARKERS):
            continue
        model_id = infer_model_id_from_cmd(cmd, known_ids, wd)
        active.append(
            {
                "pid": int(pid_s),
                "ppid": int(ppid_s) if ppid_s.isdigit() else None,
                "elapsed_sec": int(elap_s) if elap_s.isdigit() else 0,
                "cpu_pct": float(cpu_s) if cpu_s.replace(".", "", 1).isdigit() else 0.0,
                "mem_pct": float(mem_s) if mem_s.replace(".", "", 1).isdigit() else 0.0,
                "stat": stat,
                "model_id": model_id,
                "is_watchdog": "symon_watchdog.py" in cmd,
                "cmd": cmd,
            }
        )
    active.sort(key=lambda item: (item["is_watchdog"], -item["cpu_pct"], item["pid"]))
    return active


def find_latest_model_run_and_log(
    jobs: list[dict[str, Any]],
    find_spec: Callable[[str], dict[str, Any]],
    model_id: str,
) -> tuple[Path | None, dict[str, Any] | None]:
    """Locate the newest active/completed run log & metadata for `model_id` across disk + jobs."""
    for j in jobs:
        spec_mid = "symon-322m-instruct"
        try:
            spec_mid = find_spec(j["job_id"]).get("model_id", "symon-322m-instruct")
        except KeyError:
            pass
        if spec_mid == model_id and j["status"] in ("running", "stopping"):
            lp = Path(j["log_file"])
            if lp.is_file():
                return lp, {"source": "server_job", **j}

    mdir = TRAINING_ROOT / model_id
    cand_logs: list[tuple[float, Path]] = []
    if mdir.is_dir():
        for pat in ("**/training.log", "**/runs/*.log", "**/runs/**/*.log"):
            for p in mdir.glob(pat):
                if p.is_file():
                    try:
                        cand_logs.append((p.stat().st_mtime, p))
                    except OSError:
                        pass

    if LOGS_DIR.is_dir():
        for p in LOGS_DIR.glob("*.log"):
            if not p.is_file():
                continue
            try:
                head = p.read_text(encoding="utf-8", errors="ignore")[:500]
                if f"/{model_id}/" in head or (model_id == "symon-322m-instruct" and "sft_chat_" in p.name):
                    cand_logs.append((p.stat().st_mtime, p))
            except OSError:
                pass

    if not cand_logs:
        return None, None
    cand_logs.sort(key=lambda t: t[0], reverse=True)
    newest_log = cand_logs[0][1]
    run_info: dict[str, Any] = {
        "source": "disk_log",
        "log_file": str(newest_log),
        "updated_utc": datetime.fromtimestamp(cand_logs[0][0], tz=timezone.utc).isoformat(),
    }
    parent = newest_log.parent
    if (parent / "result.json").is_file():
        try:
            run_info["result"] = json.loads((parent / "result.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    if (parent / "manifest.json").is_file():
        try:
            m = json.loads((parent / "manifest.json").read_text(encoding="utf-8"))
            run_info["manifest_summary"] = {
                "max_steps": m.get("max_steps") or (m.get("cli_args") or {}).get("max_steps"),
                "init_from": m.get("init_from") or (m.get("cli_args") or {}).get("init_from"),
            }
        except Exception:
            pass
    return newest_log, run_info


def gpu_compute_mode_status() -> dict[str, Any]:
    tool = shutil.which("gpu-compute") or shutil.which("gpu-compute-mode")
    if not tool and Path("/usr/local/bin/gpu-compute-mode").is_file():
        tool = "/usr/local/bin/gpu-compute-mode"
    if not tool:
        return {"available": False, "summary": "gpu-compute-mode not installed"}
    try:
        proc = subprocess.run(
            [tool, "status"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        return {
            "available": True,
            "ok": proc.returncode == 0,
            "summary": " | ".join(lines[:4]) if lines else "unknown",
            "raw": (proc.stdout or "")[-1200:],
        }
    except Exception as exc:
        return {"available": True, "ok": False, "summary": str(exc)}


def build_model_monitor(
    model_id: str,
    *,
    jobs: list[dict[str, Any]],
    find_spec: Callable[[str], dict[str, Any]],
    tail: int = 200,
) -> dict[str, Any]:
    """Return comprehensive read-only monitoring bundle for a single Symon model."""
    models = {m["id"]: m for m in discover_models()}
    if model_id not in models:
        raise KeyError(f"Unknown model_id: {model_id}")
    model = models[model_id]
    wd = read_watchdog_status()
    all_os_trainers = discover_live_os_trainers()
    os_trainers = [p for p in all_os_trainers if p.get("model_id") == model_id]
    known_ids = list(models.keys())
    active_training_models = sorted({str(p.get("model_id")) for p in all_os_trainers if p.get("model_id")})
    active_training_model_id = (
        all_os_trainers[0].get("model_id")
        if all_os_trainers
        else (infer_model_id_from_cmd("", known_ids, wd) if wd and wd.get("status") in ("running", "paused_thermal") else None)
    )
    server_jobs = []
    for j in jobs:
        spec_mid = "symon-322m-instruct"
        try:
            spec_mid = find_spec(j["job_id"]).get("model_id", "symon-322m-instruct")
        except KeyError:
            pass
        if spec_mid == model_id:
            server_jobs.append(j)
    active_server_jobs = [j for j in server_jobs if j.get("status") in ("running", "stopping")]
    for j in active_server_jobs:
        if j.get("model_id"):
            active_training_models = sorted({*active_training_models, str(j["model_id"])})
            if not active_training_model_id:
                active_training_model_id = str(j["model_id"])

    log_path, run_info = find_latest_model_run_and_log(jobs, find_spec, model_id)
    if wd and wd.get("status") in ("running", "paused_thermal") and active_training_model_id == model_id:
        active_st = next((s for s in (wd.get("stages") or []) if s.get("status") == "running"), None)
        if active_st and active_st.get("log_file") and Path(active_st["log_file"]).is_file():
            log_path = Path(active_st["log_file"])
    raw_log = ""
    log_tail = ""
    total_lines = 0
    if log_path is not None and log_path.is_file():
        raw_log = log_path.read_text(encoding="utf-8", errors="replace")
        lines = raw_log.splitlines()
        total_lines = len(lines)
        log_tail = "\n".join(lines[-max(1, min(int(tail), 2000)):])

    parsed_metrics = parse_training_metrics(raw_log) if raw_log else parse_training_metrics("")
    datasets = [d for d in discover_datasets() if str(d.get("path", "")).startswith(f"{model_id}/")]
    checkpoints = [t for t in discover_runs() if t.get("model_id") == model_id]
    cli_recipes = [
        {
            "id": c["id"],
            "name": c["name"],
            "stage": c.get("stage"),
            "stage_label": c.get("stage_label"),
            "est_time": c.get("est_time"),
            "description": c.get("description"),
        }
        for c in public_catalog()
        if c.get("model_id") == model_id
    ]

    return {
        "model": model,
        "is_training": bool(os_trainers or active_server_jobs),
        "active_training_model_id": active_training_model_id,
        "active_training_models": active_training_models,
        "watchdog": wd,
        "live_processes": os_trainers,
        "server_jobs": server_jobs,
        "run_info": run_info,
        "metrics": parsed_metrics,
        "log_file": str(log_path) if log_path else None,
        "log_total_lines": total_lines,
        "log_text": log_tail,
        "datasets": datasets,
        "checkpoints": checkpoints,
        "cli_recipes": cli_recipes,
        "held_out_eval": model.get("held_out_eval"),
        "export_manifest": model.get("export_manifest"),
    }


def build_overview(jobs: list[dict[str, Any]]) -> dict[str, Any]:
    os_trainers = discover_live_os_trainers()
    active_by_model = {p.get("model_id") for p in os_trainers}
    models = [{**m, "is_training": m["id"] in active_by_model} for m in discover_models()]
    return {
        "training_root": str(TRAINING_ROOT),
        "python": _resolve_python(),
        "gpu_compute_mode": gpu_compute_mode_status(),
        "models": models,
        "live_os_trainers": os_trainers,
        "engines": discover_engines(),
        "datasets": discover_datasets(),
        "tracks": discover_runs(),
        "catalog": public_catalog(),
        "jobs": jobs,
    }


def build_simplified_overview(
    *,
    running_job: dict[str, Any] | None,
    active_gpu_job: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return the three canonical dashboard items backed by on-disk state and GPU lock status."""
    base_ckpt = TRAINING_ROOT / "symon-322m-instruct/pretrain/checkpoints/best.pt"
    base_summary = TRAINING_ROOT / "symon-322m-instruct/pretrain/checkpoints/run_summary.json"
    base_receipt = TRAINING_ROOT / "docs/receipts/2026-12-09-sft-baseline-receipt.md"
    base_item = {
        "id": "fineweb_36k_base",
        "name": "FineWeb 36k Base",
        "state": "complete" if base_ckpt.is_file() else "missing",
        "runnable": False,
        "summary": (
            "36k FineWeb-Edu pretraining stage. Reference `best.pt` is the starting "
            "point for every Chat SFT run and the serving candidate before export."
        ),
        "artifacts": {
            "checkpoint": str(base_ckpt) if base_ckpt.is_file() else None,
            "run_summary": str(base_summary) if base_summary.is_file() else None,
            "receipt": str(base_receipt) if base_receipt.is_file() else None,
        },
    }

    job_id = "sft_chat_7h_from_36k"
    job_spec = None
    for item in _build_job_catalog():
        if item["id"] == job_id:
            job_spec = {
                "id": item["id"],
                "name": item["name"],
                "est_time": item["est_time"],
                "uses_gpu": item["uses_gpu"],
                "long_run": item["long_run"],
                "description": item["description"],
            }
            break
    chat_item: dict[str, Any] = {
        "id": "train_symon_chat",
        "name": "Train Symon Chat",
        "subtitle": "Recommended next run · 7-hour wall-clock budget from the 36k base",
        "state": "not_started",
        "runnable": True,
        "job_id": job_id,
        "job": job_spec,
        "init_from": str(base_ckpt),
        "run_budget_hours": TARGET_RUN_HOURS,
        "summary": (
            "Assistant-masked conversational SFT. Reuses the existing train_sft.py "
            "runner through the single-GPU guard; writes into a new gitignored "
            "directory under runs/commercial-7h/ each launch. A 7-hour wall-clock "
            "watchdog SIGINTs the trainer at T-5min so it finishes the in-flight "
            "step and flushes its last checkpoint before exiting."
        ),
        "latest_run": None,
        "blocked_reason": None,
        "progress": None,
    }

    if running_job is None:
        if active_gpu_job is not None and active_gpu_job.get("job_id") != job_id:
            chat_item["state"] = "blocked"
            chat_item["blocked_reason"] = (
                f"GPU busy with '{active_gpu_job['job_id']}' (run_id={active_gpu_job['run_id']}). "
                "Stop it first or wait for completion."
            )
    else:
        chat_item["state"] = "running"
        chat_item["progress"] = {
            "run_id": running_job["run_id"],
            "started_at": running_job["started_at"],
        }

    runs_root = TRAINING_ROOT / RUNS_ROOT_REL
    completed_full: dict[str, Any] | None = None
    if runs_root.is_dir():
        candidates = []
        for sub in runs_root.iterdir():
            if not sub.is_dir():
                continue
            result = sub / "result.json"
            manifest = sub / "manifest.json"
            if not result.is_file():
                continue
            try:
                r = json.loads(result.read_text(encoding="utf-8"))
            except Exception:
                continue
            if (r.get("status") or "").lower() != "complete":
                continue
            max_steps = 0
            if manifest.is_file():
                try:
                    m = json.loads(manifest.read_text(encoding="utf-8"))
                    max_steps = int(m.get("max_steps") or m.get("cli_args", {}).get("max_steps") or 0)
                    if max_steps == 0:
                        args_list = m.get("arguments") or []
                        for i, tok in enumerate(args_list[:-1]):
                            if tok in ("--max-steps", "--max_steps"):
                                try:
                                    max_steps = int(args_list[i + 1])
                                except (TypeError, ValueError):
                                    pass
                                break
                except Exception:
                    pass
            if max_steps < 1000:
                continue
            candidates.append((sub.stat().st_mtime, sub, r))
        if candidates:
            candidates.sort(reverse=True)
            _mt, sub, r = candidates[0]
            completed_full = {
                "run_dir": str(sub),
                "result": r,
                "manifest_path": str(sub / "manifest.json"),
                "training_log_path": str(sub / "training.log") if (sub / "training.log").is_file() else None,
                "best_checkpoint": str(sub / "checkpoints/best.pt") if (sub / "checkpoints/best.pt").is_file() else None,
            }
    chat_item["latest_run"] = completed_full
    if chat_item["state"] == "not_started" and completed_full is not None:
        chat_item["state"] = "complete"

    future_item = {
        "id": "larger_symon_base",
        "name": "Larger Symon Base",
        "state": "future",
        "runnable": False,
        "summary": (
            "Only considered later if the full commercial-readiness Chat SFT still misses the "
            "quality bar. Not a runnable job from this dashboard — kept here as a "
            "placeholder so the next step is visible, not planned casually."
        ),
    }

    return {
        "ok": True,
        "items": [base_item, chat_item, future_item],
        "runbook_note": (
            "Tiny Shakespeare and TinyStories are completed foundations. "
            "Long context and sparse MoE are research tracks. "
            "All remain findable in the runbook — they have been removed from the "
            "default training list, not from disk."
        ),
    }
