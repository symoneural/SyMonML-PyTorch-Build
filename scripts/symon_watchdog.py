#!/usr/bin/env python3
"""
scripts/symon_watchdog.py — Detached Auto-Resume & MinIO Supervisor for Symon Training
======================================================================================
Supervises multi-stage first-party Symon training outside any IDE shell or web-server
cgroup (`systemd-run --user --scope` via scripts/symon_watchdog_launch.sh):
  1. Stages -> long_context_4k -> symon_322m_coder -> export_coder -> dpo_322m -> export_dpo
  2. Auto-resumes from `latest.pt` on transient crashes (up to --max-restarts per stage)
  3. Thermal guard (>=86C sustained -> graceful SIGINT -> cool down <=74C -> resume)
  4. Disk guard (<8 GiB free -> clean pause) & hang/stall guard
  5. After each completed stage, syncs checkpoints/*.pt & exports to MinIO (`sync_artifacts.sh push`)
  6. Writes live atomic JSON telemetry to `training/watchdog_status.json` every poll cycle
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TRAINING_ROOT = REPO_ROOT / "training"
STATUS_PATH = TRAINING_ROOT / "watchdog_status.json"
DEFAULT_LOG = TRAINING_ROOT / "watchdog.log"

STEP_RE = re.compile(r"step\s+(\d+)/(\d+)\s*\|\s*loss\s+([0-9.]+)")
VAL_RE = re.compile(r"\[EVAL\s+step\s+(\d+)\]\s*val_loss\s+([0-9.]+)")
DPO_VAL_RE = re.compile(r"\[EVAL\s+step\s+(\d+)\].*?val_acc\s+([0-9.]+)%")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _query_gpu() -> dict[str, Any]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        if not out:
            return {}
        parts = [p.strip() for p in out.splitlines()[0].split(",")]
        return {
            "temp_c": int(float(parts[0])),
            "util_pct": int(float(parts[1])),
            "vram_used_mib": int(float(parts[2])),
            "vram_total_mib": int(float(parts[3])),
        }
    except Exception:
        return {}


def _disk_free_gb() -> float:
    usage = shutil.disk_usage(REPO_ROOT)
    return round(usage.free / (1024**3), 2)


def _parse_log_progress(log_path: Path) -> dict[str, Any]:
    if not log_path.is_file():
        return {}
    try:
        lines = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-120:]
    except Exception:
        return {}
    latest_step: int | None = None
    target_step: int | None = None
    latest_loss: float | None = None
    latest_val_loss: float | None = None
    latest_val_acc: float | None = None
    for ln in lines:
        m = STEP_RE.search(ln)
        if m:
            latest_step = int(m.group(1))
            target_step = int(m.group(2))
            latest_loss = float(m.group(3))
        mv = VAL_RE.search(ln)
        if mv:
            latest_val_loss = float(mv.group(2))
        md = DPO_VAL_RE.search(ln)
        if md:
            latest_val_acc = float(md.group(2))
    return {
        "latest_step": latest_step,
        "target_step": target_step,
        "latest_loss": latest_loss,
        "latest_val_loss": latest_val_loss,
        "latest_val_acc": latest_val_acc,
    }


def _kill_process_group(proc: subprocess.Popen, sig: int = signal.SIGINT, wait_sec: int = 25) -> None:
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, sig)
    except Exception:
        try:
            proc.send_signal(sig)
        except Exception:
            pass
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.5)
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def build_pipeline_stages(
    long_ctx_steps: int,
    coder_steps: int,
    dpo_steps: int,
    instruct_steps: int = 0,
    instruct_dpo_steps: int = 0,
) -> list[dict[str, Any]]:
    model_dir = TRAINING_ROOT / "symon-322m-instruct"
    llama_cpp = REPO_ROOT / "engine/cpp/src/llama.cpp"
    llama_args = ["--llama-cpp-dir", str(llama_cpp)] if llama_cpp.is_dir() else []

    stages: list[dict[str, Any]] = []
    long_ctx_script = model_dir / "labs/long_context/run.sh"
    if long_ctx_script.is_file():
        stages.append(
            {
                "name": "long_context_4k",
                "kind": "train",
                "cmd": [
                    "bash",
                    str(long_ctx_script),
                    "run",
                    "--max-steps",
                    str(long_ctx_steps),
                    "--decay-steps",
                    str(max(200, long_ctx_steps // 5)),
                ],
                "log_file": str(model_dir / "labs/long_context/runs/long_context_4k.log"),
                "checkpoint_dir": str(model_dir / "labs/long_context/checkpoints"),
                "resume_ok": True,
                "sync_minio": True,
            }
        )
    stages.extend(
        [
            {
                "name": "symon_322m_coder_sft",
                "kind": "train",
                "cmd": [
                    "bash",
                    str(model_dir / "sft/run_coder_sft.sh"),
                    "run",
                    "--max-steps",
                    str(coder_steps),
                ],
                "log_file": str(model_dir / "sft/runs/symon-322m-coder/training.log"),
                "checkpoint_dir": str(model_dir / "sft/runs/symon-322m-coder/checkpoints"),
                "resume_ok": True,
                "sync_minio": True,
            },
            {
                "name": "export_coder_sft",
                "kind": "export",
                "cmd": [
                    "bash",
                    str(model_dir / "deploy/run_export.sh"),
                    "--checkpoint",
                    str(model_dir / "sft/runs/symon-322m-coder/checkpoints/best.pt"),
                    "--out-dir",
                    str(model_dir / "deploy/exports/symon_322m_coder_hf"),
                    "--model-name",
                    "Symon-322M-Coder",
                    "--author",
                    "Garrett McDonald (SyMoNeuRaL)",
                    "--organization",
                    "SymonSaysLLC",
                    *llama_args,
                ],
                "log_file": str(model_dir / "sft/runs/symon-322m-coder/export.log"),
                "checkpoint_dir": str(model_dir / "sft/runs/symon-322m-coder/checkpoints"),
                "resume_ok": False,
                "sync_minio": True,
            },
        ]
    )

    if dpo_steps > 0:
        coder_dpo_run = model_dir / "align/dpo/runs/coder-dpo"
        coder_dpo_ckpt = coder_dpo_run / "checkpoints"
        stages.extend(
            [
                {
                    "name": "dpo_coder_align",
                    "kind": "train",
                    "cmd": [
                        "bash",
                        str(model_dir / "align/dpo/run.sh"),
                        "run",
                        "--checkpoint-dir",
                        str(coder_dpo_ckpt),
                        "--init-from",
                        str(model_dir / "sft/runs/symon-322m-coder/checkpoints/best.pt"),
                        "--max-steps",
                        str(dpo_steps),
                        "--model-name",
                        "Symon-322M-Coder-DPO",
                    ],
                    "env": {
                        "SYMON_DPO_CKPT_DIR": str(coder_dpo_ckpt),
                        "SYMON_DPO_RUN_DIR": str(coder_dpo_run),
                        "SYMON_DPO_INIT": str(model_dir / "sft/runs/symon-322m-coder/checkpoints/best.pt"),
                    },
                    "log_file": str(coder_dpo_run / "dpo_322m.log"),
                    "checkpoint_dir": str(coder_dpo_ckpt),
                    "resume_ok": True,
                    "sync_minio": True,
                },
                {
                    "name": "export_coder_dpo",
                    "kind": "export",
                    "cmd": [
                        "bash",
                        str(model_dir / "deploy/run_export.sh"),
                        "--checkpoint",
                        str(coder_dpo_ckpt / "best.pt"),
                        "--out-dir",
                        str(model_dir / "deploy/exports/symon_322m_coder_dpo_hf"),
                        "--model-name",
                        "Symon-322M-Coder-DPO",
                        "--author",
                        "Garrett McDonald (SyMoNeuRaL)",
                        "--organization",
                        "SymonSaysLLC",
                        *llama_args,
                    ],
                    "log_file": str(coder_dpo_run / "export.log"),
                    "checkpoint_dir": str(coder_dpo_ckpt),
                    "resume_ok": False,
                    "sync_minio": True,
                },
            ]
        )

    if instruct_steps > 0:
        instruct_run = model_dir / "sft/runs/symon-322m-instruct-4k"
        instruct_ckpt = instruct_run / "checkpoints"
        stages.extend(
            [
                {
                    "name": "symon_322m_instruct_sft",
                    "kind": "train",
                    "cmd": [
                        "bash",
                        str(model_dir / "sft/run_instruct_4k.sh"),
                        "run",
                        "--max-steps",
                        str(instruct_steps),
                    ],
                    "log_file": str(instruct_run / "training.log"),
                    "checkpoint_dir": str(instruct_ckpt),
                    "resume_ok": True,
                    "sync_minio": True,
                },
                {
                    "name": "export_instruct_4k",
                    "kind": "export",
                    "cmd": [
                        "bash",
                        str(model_dir / "deploy/run_export.sh"),
                        "--checkpoint",
                        str(instruct_ckpt / "best.pt"),
                        "--out-dir",
                        str(model_dir / "deploy/exports/symon_322m_instruct_4k_hf"),
                        "--model-name",
                        "Symon-322M-Instruct-4K",
                        "--author",
                        "Garrett McDonald (SyMoNeuRaL)",
                        "--organization",
                        "SymonSaysLLC",
                        *llama_args,
                    ],
                    "log_file": str(instruct_run / "export.log"),
                    "checkpoint_dir": str(instruct_ckpt),
                    "resume_ok": False,
                    "sync_minio": True,
                },
            ]
        )

    if instruct_dpo_steps > 0 and instruct_steps > 0:
        inst_dpo_run = model_dir / "align/dpo/runs/instruct-4k-dpo"
        inst_dpo_ckpt = inst_dpo_run / "checkpoints"
        stages.extend(
            [
                {
                    "name": "dpo_instruct_align",
                    "kind": "train",
                    "cmd": [
                        "bash",
                        str(model_dir / "align/dpo/run.sh"),
                        "run",
                        "--checkpoint-dir",
                        str(inst_dpo_ckpt),
                        "--init-from",
                        str(model_dir / "sft/runs/symon-322m-instruct-4k/checkpoints/best.pt"),
                        "--max-steps",
                        str(instruct_dpo_steps),
                        "--model-name",
                        "Symon-322M-Instruct-4K-DPO",
                    ],
                    "env": {
                        "SYMON_DPO_CKPT_DIR": str(inst_dpo_ckpt),
                        "SYMON_DPO_RUN_DIR": str(inst_dpo_run),
                        "SYMON_DPO_INIT": str(model_dir / "sft/runs/symon-322m-instruct-4k/checkpoints/best.pt"),
                    },
                    "log_file": str(inst_dpo_run / "dpo_322m.log"),
                    "checkpoint_dir": str(inst_dpo_ckpt),
                    "resume_ok": True,
                    "sync_minio": True,
                },
                {
                    "name": "export_instruct_dpo",
                    "kind": "export",
                    "cmd": [
                        "bash",
                        str(model_dir / "deploy/run_export.sh"),
                        "--checkpoint",
                        str(inst_dpo_ckpt / "best.pt"),
                        "--out-dir",
                        str(model_dir / "deploy/exports/symon_322m_instruct_4k_dpo_hf"),
                        "--model-name",
                        "Symon-322M-Instruct-4K-DPO",
                        "--author",
                        "Garrett McDonald (SyMoNeuRaL)",
                        "--organization",
                        "SymonSaysLLC",
                        *llama_args,
                    ],
                    "log_file": str(inst_dpo_run / "export.log"),
                    "checkpoint_dir": str(inst_dpo_ckpt),
                    "resume_ok": False,
                    "sync_minio": True,
                },
            ]
        )
    return stages


def build_visual_pipeline_stages(visual_steps: int = 1000, *, full_lineup: bool = False) -> list[dict[str, Any]]:
    """Build Symon Core visual pipeline stages ordered by ASAP #1-#4 then remaining waves."""
    asap_order = [
        ("symon-sticker", True),   # #1 ASAP: seeds symon_vision_core.safetensors
        ("symon-upscale", True),   # #2 ASAP: inherits symon_vision_core.safetensors
        ("symon-generate", True),  # #3 ASAP: seeds symon_{vae,unet}_core.safetensors
        ("symon-restyle", True),   # #4 ASAP: inherits symon_{vae,unet}_core.safetensors
    ]
    full_tail = [
        ("symon-restore", True),
        ("symon-read", True),
        ("symon-inspect", True),
        ("symon-compare", True),
        ("symon-repair", True),
        ("symon-describe", True),
    ]
    selected = asap_order + (full_tail if full_lineup else [])
    stages: list[dict[str, Any]] = []
    for mid, sync_minio in selected:
        mdir = TRAINING_ROOT / mid
        stages.append(
            {
                "name": mid.replace("-", "_"),
                "kind": "train",
                "cmd": [
                    "bash",
                    str(REPO_ROOT / "scripts" / "symon_model_ops.sh"),
                    mid,
                    "train",
                    "run",
                ],
                "env": {
                    "SYMON_STEPS": str(max(10, int(visual_steps))),
                    "SYMON_BATCH_SIZE": "8",
                },
                "log_file": str(mdir / "runs" / "train.log"),
                "checkpoint_dir": str(mdir / "checkpoints"),
                "resume_ok": True,
                "sync_minio": sync_minio,
            }
        )
    return stages


def build_first_party_continuous_stages(
    coder_max_steps: int = 6500,
    dpo_steps: int = 500,
    visual_steps: int = 3000,
    *,
    full_visual_lineup: bool = True,
) -> list[dict[str, Any]]:
    """Build 100% first-party continuous pipeline: Coder-6500 + DPO + ASAP Imager (or full vision)."""
    model_dir = TRAINING_ROOT / "symon-322m-instruct"
    llama_cpp = REPO_ROOT / "engine/cpp/src/llama.cpp"
    llama_args = ["--llama-cpp-dir", str(llama_cpp)] if llama_cpp.is_dir() else []

    coder_ext_run = model_dir / "sft/runs/symon-322m-coder-6500"
    coder_ext_ckpt = coder_ext_run / "checkpoints"
    coder_dpo_run = model_dir / "align/dpo/runs/coder-6500-dpo"
    coder_dpo_ckpt = coder_dpo_run / "checkpoints"

    stages: list[dict[str, Any]] = [
        {
            "name": "symon_322m_coder_extend_6500",
            "kind": "train",
            "cmd": [
                "bash",
                str(model_dir / "sft/run_coder_sft.sh"),
                "run",
                "--checkpoint-dir",
                str(coder_ext_ckpt),
                "--max-steps",
                str(coder_max_steps),
                "--resume",
            ],
            "log_file": str(coder_ext_run / "training.log"),
            "checkpoint_dir": str(coder_ext_ckpt),
            "resume_ok": True,
            "sync_minio": True,
        },
        {
            "name": "export_coder_6500_sft",
            "kind": "export",
            "cmd": [
                "bash",
                str(model_dir / "deploy/run_export.sh"),
                "--checkpoint",
                str(coder_ext_ckpt / "best.pt"),
                "--out-dir",
                str(model_dir / "deploy/exports/symon_322m_coder_6500_hf"),
                "--model-name",
                "Symon-322M-Coder-6500",
                "--author",
                "Garrett McDonald (SyMoNeuRaL)",
                "--organization",
                "SymonSaysLLC",
                *llama_args,
            ],
            "log_file": str(coder_ext_run / "export.log"),
            "checkpoint_dir": str(coder_ext_ckpt),
            "resume_ok": False,
            "sync_minio": True,
        },
        {
            "name": "dpo_coder_6500_align",
            "kind": "train",
            "cmd": [
                "bash",
                str(model_dir / "align/dpo/run.sh"),
                "run",
                "--checkpoint-dir",
                str(coder_dpo_ckpt),
                "--init-from",
                str(coder_ext_ckpt / "best.pt"),
                "--max-steps",
                str(dpo_steps),
                "--model-name",
                "Symon-322M-Coder-6500-DPO",
            ],
            "env": {
                "SYMON_DPO_CKPT_DIR": str(coder_dpo_ckpt),
                "SYMON_DPO_RUN_DIR": str(coder_dpo_run),
                "SYMON_DPO_INIT": str(coder_ext_ckpt / "best.pt"),
            },
            "log_file": str(coder_dpo_run / "dpo_322m.log"),
            "checkpoint_dir": str(coder_dpo_ckpt),
            "resume_ok": True,
            "sync_minio": True,
        },
        {
            "name": "export_coder_6500_dpo",
            "kind": "export",
            "cmd": [
                "bash",
                str(model_dir / "deploy/run_export.sh"),
                "--checkpoint",
                str(coder_dpo_ckpt / "best.pt"),
                "--out-dir",
                str(model_dir / "deploy/exports/symon_322m_coder_6500_dpo_hf"),
                "--model-name",
                "Symon-322M-Coder-6500-DPO",
                "--author",
                "Garrett McDonald (SyMoNeuRaL)",
                "--organization",
                "SymonSaysLLC",
                *llama_args,
            ],
            "log_file": str(coder_dpo_run / "export.log"),
            "checkpoint_dir": str(coder_dpo_ckpt),
            "resume_ok": False,
            "sync_minio": True,
        },
    ]
    stages.extend(build_visual_pipeline_stages(visual_steps, full_lineup=full_visual_lineup))
    return stages


def build_coder_ladder_local_stages(
    b_steps: int = 1500,
    c_steps: int = 24000,
    d_steps: int = 30000,
) -> list[dict[str, Any]]:
    """
    Build the on-box 100% first-party Symon-Coder progression ladder (Rungs B -> C -> D):
      symon-coder-b (322M FIM + Unit-Test RL) -> export
      symon-coder-c (560M Scratch Dense) -> export
      symon-coder-d (1.16B 8K Scratch w/ Host RAM AdamW) -> export
    """
    ladder_dir = TRAINING_ROOT / "symon-14b-coder"
    script_dir = REPO_ROOT / "scripts/training/symon-14b-coder-ladder"
    return [
        {
            "name": "symon_coder_b_fim_rl",
            "kind": "train",
            "cmd": ["bash", str(script_dir / "run_coder_b.sh"), "fim-rl", "--steps", str(b_steps)],
            "log_file": str(ladder_dir / "rungs/symon-coder-b/runs/train.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-b/checkpoints"),
            "resume_ok": True,
            "sync_minio": True,
        },
        {
            "name": "export_symon_coder_b",
            "kind": "export",
            "cmd": ["bash", str(script_dir / "run_coder_b.sh"), "export"],
            "log_file": str(ladder_dir / "rungs/symon-coder-b/runs/export.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-b/checkpoints"),
            "resume_ok": False,
            "sync_minio": True,
        },
        {
            "name": "symon_coder_c_560m",
            "kind": "train",
            "cmd": ["bash", str(script_dir / "run_coder_c.sh"), "train", "--steps", str(c_steps)],
            "log_file": str(ladder_dir / "rungs/symon-coder-c/runs/train.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-c/checkpoints"),
            "resume_ok": True,
            "sync_minio": True,
        },
        {
            "name": "export_symon_coder_c",
            "kind": "export",
            "cmd": ["bash", str(script_dir / "run_coder_c.sh"), "export"],
            "log_file": str(ladder_dir / "rungs/symon-coder-c/runs/export.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-c/checkpoints"),
            "resume_ok": False,
            "sync_minio": True,
        },
        {
            "name": "symon_coder_d_1160m",
            "kind": "train",
            "cmd": ["bash", str(script_dir / "run_coder_d.sh"), "train", "--steps", str(d_steps)],
            "log_file": str(ladder_dir / "rungs/symon-coder-d/runs/train.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-d/checkpoints"),
            "resume_ok": True,
            "sync_minio": True,
        },
        {
            "name": "export_symon_coder_d",
            "kind": "export",
            "cmd": ["bash", str(script_dir / "run_coder_d.sh"), "export"],
            "log_file": str(ladder_dir / "rungs/symon-coder-d/runs/export.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-d/checkpoints"),
            "resume_ok": False,
            "sync_minio": True,
        },
        {
            "name": "symon_coder_e_2960m",
            "kind": "train",
            "cmd": ["bash", str(script_dir / "run_coder_e.sh"), "train", "--steps", str(d_steps)],
            "log_file": str(ladder_dir / "rungs/symon-coder-e/runs/train.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-e/checkpoints"),
            "resume_ok": True,
            "sync_minio": True,
        },
        {
            "name": "export_symon_coder_e",
            "kind": "export",
            "cmd": ["bash", str(script_dir / "run_coder_e.sh"), "export"],
            "log_file": str(ladder_dir / "rungs/symon-coder-e/runs/export.log"),
            "checkpoint_dir": str(ladder_dir / "rungs/symon-coder-e/checkpoints"),
            "resume_ok": False,
            "sync_minio": True,
        },
    ]


def _sync_minio(log_fh) -> None:
    sync_sh = TRAINING_ROOT / "sync_artifacts.sh"
    if not sync_sh.is_file():
        return
    log_fh.write(f"\n[watchdog {_utc_now()}] Syncing artifacts -> MinIO ...\n")
    log_fh.flush()
    try:
        res = subprocess.run(
            ["bash", str(sync_sh), "push"],
            cwd=str(REPO_ROOT),
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            timeout=900,
        )
        log_fh.write(f"[watchdog {_utc_now()}] MinIO sync exit={res.returncode}\n")
    except Exception as exc:
        log_fh.write(f"[watchdog {_utc_now()}] [warn] MinIO sync skipped/failed: {exc}\n")
    log_fh.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description="Symon Detached Training Watchdog")
    parser.add_argument(
        "--pipeline",
        choices=[
            "first_party_coder_v1",
            "first_party_overnight_v2",
            "first_party_coder_extend_v1",
            "direct_commercial_v1",
            "coder_ladder_local_v1",
            "imager_asap_v1",
            "imager_vision_full_v1",
        ],
        default="first_party_overnight_v2",
    )
    parser.add_argument("--visual-steps", type=int, default=1000)
    parser.add_argument("--long-ctx-steps", type=int, default=3000)
    parser.add_argument("--coder-steps", type=int, default=4000)
    parser.add_argument("--dpo-steps", type=int, default=500)
    parser.add_argument("--instruct-steps", type=int, default=4000)
    parser.add_argument("--instruct-dpo-steps", type=int, default=500)
    parser.add_argument("--max-restarts", type=int, default=3)
    parser.add_argument("--poll-sec", type=int, default=15)
    parser.add_argument("--thermal-pause-c", type=int, default=86)
    parser.add_argument("--thermal-resume-c", type=int, default=74)
    parser.add_argument("--min-disk-gb", type=float, default=8.0)
    parser.add_argument("--stall-timeout-sec", type=int, default=1200)
    parser.add_argument("--status-file", type=Path, default=STATUS_PATH)
    parser.add_argument("--watchdog-log", type=Path, default=DEFAULT_LOG)
    parser.add_argument("--cmd-json", type=str, default="", help="Single custom command JSON array (for testing)")
    parser.add_argument("--cmd-log", type=Path, default=None)
    parser.add_argument("--start-stage", type=str, default="", help="Skip prior completed stages and start at named stage")
    args = parser.parse_args()

    if args.cmd_json:
        stages = [
            {
                "name": "custom_cmd",
                "kind": "train",
                "cmd": json.loads(args.cmd_json),
                "log_file": str(args.cmd_log or (TRAINING_ROOT / "watchdog_custom.log")),
                "checkpoint_dir": str(TRAINING_ROOT),
                "resume_ok": True,
                "sync_minio": False,
            }
        ]
    else:
        if args.pipeline == "first_party_coder_v1":
            stages = build_pipeline_stages(args.long_ctx_steps, args.coder_steps, args.dpo_steps, 0, 0)
        elif args.pipeline == "first_party_coder_extend_v1":
            stages = build_first_party_continuous_stages(coder_max_steps=6500, dpo_steps=args.dpo_steps, visual_steps=max(3000, args.visual_steps), full_visual_lineup=True)
        elif args.pipeline == "direct_commercial_v1":
            stages = build_first_party_continuous_stages(coder_max_steps=6500, dpo_steps=args.dpo_steps, visual_steps=max(3000, args.visual_steps), full_visual_lineup=False)
        elif args.pipeline == "coder_ladder_local_v1":
            stages = build_coder_ladder_local_stages()
        elif args.pipeline == "imager_asap_v1":
            stages = build_visual_pipeline_stages(args.visual_steps, full_lineup=False)
        elif args.pipeline == "imager_vision_full_v1":
            stages = build_visual_pipeline_stages(args.visual_steps, full_lineup=True)
        else:
            stages = build_pipeline_stages(
                args.long_ctx_steps,
                args.coder_steps,
                args.dpo_steps,
                args.instruct_steps,
                args.instruct_dpo_steps,
            )

    stop_requested = False
    active_proc: subprocess.Popen | None = None

    def _on_sig(signum, _frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _on_sig)
    signal.signal(signal.SIGINT, _on_sig)

    state: dict[str, Any] = {
        "schema": 1,
        "pipeline": args.pipeline if not args.cmd_json else "custom",
        "status": "running",
        "watchdog_pid": os.getpid(),
        "child_pid": None,
        "started_utc": _utc_now(),
        "updated_utc": _utc_now(),
        "current_stage": None,
        "stages": [
            {
                "name": s["name"],
                "kind": s["kind"],
                "status": "pending",
                "restarts": 0,
                "log_file": s["log_file"],
                "checkpoint_dir": s["checkpoint_dir"],
            }
            for s in stages
        ],
        "gpu": _query_gpu(),
        "disk_free_gb": _disk_free_gb(),
    }
    start_stage_idx = 0
    if args.start_stage:
        stage_names = [s["name"] for s in stages]
        if args.start_stage not in stage_names:
            raise ValueError(f"Unknown --start-stage {args.start_stage!r}. Valid: {stage_names}")
        start_stage_idx = stage_names.index(args.start_stage)
        for p_idx in range(start_stage_idx):
            state["stages"][p_idx]["status"] = "completed"
    _atomic_write_json(args.status_file, state)

    args.watchdog_log.parent.mkdir(parents=True, exist_ok=True)
    with args.watchdog_log.open("a", encoding="utf-8") as wlog:
        wlog.write(f"\n=== symon_watchdog started pid={os.getpid()} utc={state['started_utc']} ===\n")
        wlog.flush()

        for idx, stage in enumerate(stages):
            if idx < start_stage_idx:
                continue
            if stop_requested:
                break
            st_rec = state["stages"][idx]
            st_rec["status"] = "running"
            st_rec["started_utc"] = _utc_now()
            state["current_stage"] = stage["name"]

            restarts = 0
            stage_log_path = Path(stage["log_file"])
            stage_log_path.parent.mkdir(parents=True, exist_ok=True)

            while not stop_requested:
                free_gb = _disk_free_gb()
                state["disk_free_gb"] = free_gb
                if free_gb < args.min_disk_gb:
                    st_rec["status"] = "paused_low_disk"
                    state["status"] = "failed"
                    state["error"] = f"Low disk space ({free_gb:.2f} GB < {args.min_disk_gb:.2f} GB)"
                    _atomic_write_json(args.status_file, state)
                    wlog.write(f"[watchdog {_utc_now()}] ABORT: {state['error']}\n")
                    return 2

                wlog.write(
                    f"[watchdog {_utc_now()}] Launching stage '{stage['name']}' (attempt {restarts + 1}): {' '.join(stage['cmd'])}\n"
                )
                wlog.flush()

                # Stage scripts already pipe into their log file if bash `tee` isn't double-writing;
                # if stage is direct python or custom, redirect stdout to stage_log_path cleanly.
                # Only redirect to file when script itself isn't using `| tee` on same path.
                cmd_str = " ".join(stage["cmd"])
                uses_own_tee = "long_context/run.sh" in cmd_str or "align/dpo/run.sh" in cmd_str
                if uses_own_tee:
                    stdout_target = wlog
                else:
                    stage_fh = stage_log_path.open("a", encoding="utf-8")
                    stdout_target = stage_fh

                proc_env = os.environ.copy()
                proc_env.setdefault("SYMON_NO_TEE", "1")
                proc_env.update(stage.get("env") or {})
                active_proc = subprocess.Popen(
                    stage["cmd"],
                    cwd=str(REPO_ROOT),
                    env=proc_env,
                    stdout=stdout_target,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                if not uses_own_tee:
                    stage_fh.close()

                state["child_pid"] = active_proc.pid
                last_log_mtime = time.time()
                hot_streak = 0
                paused_thermal = False

                while active_proc.poll() is None:
                    if stop_requested:
                        wlog.write(f"[watchdog {_utc_now()}] Signal received; stopping stage '{stage['name']}' safely...\n")
                        wlog.flush()
                        _kill_process_group(active_proc, signal.SIGINT, wait_sec=90)
                        break

                    gpu = _query_gpu()
                    free_gb = _disk_free_gb()
                    prog = _parse_log_progress(stage_log_path)
                    now_ts = time.time()
                    if stage_log_path.is_file():
                        cur_mtime = stage_log_path.stat().st_mtime
                        if cur_mtime > last_log_mtime:
                            last_log_mtime = cur_mtime

                    state.update(
                        {
                            "updated_utc": _utc_now(),
                            "gpu": gpu,
                            "disk_free_gb": free_gb,
                            "latest_step": prog.get("latest_step"),
                            "target_step": prog.get("target_step"),
                            "latest_loss": prog.get("latest_loss"),
                            "latest_val_loss": prog.get("latest_val_loss"),
                            "latest_val_acc": prog.get("latest_val_acc"),
                        }
                    )
                    _atomic_write_json(args.status_file, state)

                    if gpu.get("temp_c", 0) >= args.thermal_pause_c:
                        hot_streak += 1
                    else:
                        hot_streak = 0

                    if hot_streak >= 3:
                        paused_thermal = True
                        state["status"] = "paused_thermal"
                        _atomic_write_json(args.status_file, state)
                        wlog.write(
                            f"[watchdog {_utc_now()}] Thermal guard triggered ({gpu.get('temp_c')}C >= {args.thermal_pause_c}C). Pausing cleanly...\n"
                        )
                        wlog.flush()
                        _kill_process_group(active_proc, signal.SIGINT, wait_sec=30)
                        cool_start = time.monotonic()
                        while not stop_requested and (time.monotonic() - cool_start) < 600:
                            g2 = _query_gpu()
                            state["gpu"] = g2
                            state["updated_utc"] = _utc_now()
                            _atomic_write_json(args.status_file, state)
                            if g2.get("temp_c", 0) <= args.thermal_resume_c:
                                break
                            time.sleep(10)
                        state["status"] = "running"
                        break

                    if (
                        stage["kind"] == "train"
                        and args.stall_timeout_sec > 0
                        and (now_ts - last_log_mtime) > args.stall_timeout_sec
                        and gpu.get("util_pct", 0) == 0
                    ):
                        wlog.write(
                            f"[watchdog {_utc_now()}] Stall detected ({int(now_ts - last_log_mtime)}s silent, 0% GPU); interrupting for resume...\n"
                        )
                        wlog.flush()
                        _kill_process_group(active_proc, signal.SIGINT, wait_sec=20)
                        break

                    time.sleep(max(1, args.poll_sec))

                rc = active_proc.poll()
                active_proc = None
                state["child_pid"] = None

                if stop_requested:
                    st_rec["status"] = "stopped"
                    state["status"] = "stopped"
                    _atomic_write_json(args.status_file, state)
                    return 0

                if paused_thermal:
                    continue

                if rc == 0:
                    st_rec["status"] = "completed"
                    st_rec["finished_utc"] = _utc_now()
                    st_rec.update(_parse_log_progress(stage_log_path))
                    _atomic_write_json(args.status_file, state)
                    wlog.write(f"[watchdog {_utc_now()}] Stage '{stage['name']}' COMPLETED.\n")
                    wlog.flush()
                    if stage.get("sync_minio"):
                        _sync_minio(wlog)
                    break

                restarts += 1
                st_rec["restarts"] = restarts
                if restarts > args.max_restarts:
                    st_rec["status"] = "failed"
                    st_rec["exit_code"] = rc
                    state["status"] = "failed"
                    state["error"] = f"Stage '{stage['name']}' exited with code {rc} after {args.max_restarts} restarts"
                    _atomic_write_json(args.status_file, state)
                    wlog.write(f"[watchdog {_utc_now()}] FAILED: {state['error']}\n")
                    wlog.flush()
                    return int(rc or 1)

                wlog.write(
                    f"[watchdog {_utc_now()}] Stage '{stage['name']}' exited code={rc}; auto-resuming in 15s ({restarts}/{args.max_restarts})...\n"
                )
                wlog.flush()
                time.sleep(15)

        state["status"] = "stopped" if stop_requested else "completed"
        state["current_stage"] = None
        state["finished_utc"] = _utc_now()
        _atomic_write_json(args.status_file, state)
        wlog.write(f"[watchdog {_utc_now()}] Pipeline finished with status={state['status']}\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
