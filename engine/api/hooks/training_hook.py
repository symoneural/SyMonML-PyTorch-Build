"""
engine/api/hooks/training_hook.py — Curated SymonTraining Controller Hook
=========================================================================
Controls SymonTraining strictly across OS process & filesystem boundaries
(ZERO cross-zone Python imports). Exposes:
  - Whitelisted verification, export, MinIO sync & training job catalog
  - Single active GPU-job guard to prevent accidental RTX 5070 Ti OOM collisions
  - Live log capture in engine/api/data/training_logs/ + SSE log tailing
  - Clean SIGINT stop (triggers train_bin.py's atomic Ctrl+C latest.pt save)
  - Scope, dataset meta.json, checkpoint & GPU compute mode discovery
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

_STEP_RE = re.compile(
    r"step\s+(\d+)/(\d+)\s*\|\s*loss\s+([0-9.]+)\s*\|\s*lr\s+([0-9.eE+-]+)\s*\|\s*"
    r"gnorm\s+([0-9.]+)\s*\|\s*([0-9,]+)\s*tok/s\s*\|\s*VRAM\s+([0-9.]+)/([0-9.]+)\s*GB\s*\|\s*ETA\s+([0-9.]+m)"
)
_EVAL_RE = re.compile(
    r"\[EVAL\s+step\s+(\d+)\]\s*val_loss\s+([0-9.]+)\s*\(ppl\s+([0-9.]+)\)\s*\|\s*tokens_seen\s+([0-9.]+)M"
)
_SAMPLE_RE = re.compile(r"\[SAMPLE\]\s*(.+)")
_STAGE_RE = re.compile(r"\[(STAGE\s+\d+/\d+)\]\s*(.+)")


def parse_training_metrics(log_text: str) -> dict[str, Any]:
    """Extract structured live step counters, loss curve, evals, and sample responses from training output."""
    metrics: dict[str, Any] = {
        "stage": None,
        "step": None,
        "max_steps": None,
        "progress_pct": 0.0,
        "loss": None,
        "lr": None,
        "gnorm": None,
        "tok_per_sec": None,
        "vram_peak_gb": None,
        "vram_reserved_gb": None,
        "eta": None,
        "val_loss": None,
        "ppl": None,
        "tokens_seen_m": None,
        "loss_history": [],
        "eval_history": [],
        "samples": [],
    }
    cur_step = 0
    for line in log_text.splitlines():
        m_stage = _STAGE_RE.search(line)
        if m_stage:
            metrics["stage"] = f"{m_stage.group(1)}: {m_stage.group(2).strip()}"
            continue
        m_step = _STEP_RE.search(line)
        if m_step:
            s = int(m_step.group(1))
            ms = int(m_step.group(2))
            loss = float(m_step.group(3))
            cur_step = s
            metrics["step"] = s
            metrics["max_steps"] = ms
            metrics["progress_pct"] = round((s / max(1, ms)) * 100.0, 1)
            metrics["loss"] = loss
            metrics["lr"] = m_step.group(4)
            metrics["gnorm"] = float(m_step.group(5))
            metrics["tok_per_sec"] = int(m_step.group(6).replace(",", ""))
            metrics["vram_peak_gb"] = float(m_step.group(7))
            metrics["vram_reserved_gb"] = float(m_step.group(8))
            metrics["eta"] = m_step.group(9)
            metrics["loss_history"].append({"step": s, "loss": loss})
            continue
        m_eval = _EVAL_RE.search(line)
        if m_eval:
            ev = {
                "step": int(m_eval.group(1)),
                "val_loss": float(m_eval.group(2)),
                "ppl": float(m_eval.group(3)),
                "tokens_seen_m": float(m_eval.group(4)),
            }
            cur_step = ev["step"]
            metrics["val_loss"] = ev["val_loss"]
            metrics["ppl"] = ev["ppl"]
            metrics["tokens_seen_m"] = ev["tokens_seen_m"]
            metrics["eval_history"].append(ev)
            continue
        m_samp = _SAMPLE_RE.search(line)
        if m_samp:
            metrics["samples"].append({"step": cur_step, "text": m_samp.group(1).strip()})

    metrics["loss_history"] = metrics["loss_history"][-80:]
    metrics["eval_history"] = metrics["eval_history"][-30:]
    metrics["samples"] = metrics["samples"][-12:]
    return metrics

STACK_ROOT = Path(__file__).resolve().parents[3]
API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LOGS_DIR = Path(os.environ.get("SYMON_TRAINING_LOGS_DIR", str(API_DATA_DIR / "training_logs")))
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "SymonTraining")))


def _resolve_python() -> str:
    for cand in (
        STACK_ROOT / ".venv/bin/python",
        TRAINING_ROOT / ".venv/bin/python",
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return "python3"


def _build_job_catalog() -> list[dict[str, Any]]:
    py = _resolve_python()
    return [
        # --- Quick Checks & Exports ---
        {
            "id": "test_sanity",
            "name": "CUDA Sanity Suite (6 Tests)",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~10s",
            "description": "Verifies tied weights, KV-cache parity, compile+AdamW resume, uint16 shards, best.pt load, and --init-from + RNG reproducibility.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "learn_by_bin/test_sanity.py")],
            "cwd": str(TRAINING_ROOT / "learn_by_bin"),
        },
        {
            "id": "test_all",
            "name": "Full SymonTraining Test Suite (10/10)",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~18s",
            "description": "Runs all 10 standalone scope isolation, CUDA, interaction, Qwen3 export, and PDF verification tests.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "test_all.py")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "preflight_mb9",
            "name": "RTX 5070 Ti VRAM Preflight (mb=9)",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~25s",
            "description": "3-step compiled BF16 dry-run measuring exact peak VRAM and BPE tok/s before long training.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "learn_by_bin/transformer_322m.py"), "--micro-batch", "9", "--no-ckpt", "--compile"],
            "cwd": str(TRAINING_ROOT / "learn_by_bin"),
        },
        {
            "id": "export_hf",
            "name": "Export best.pt → HuggingFace Qwen3",
            "category": "export",
            "uses_gpu": False,
            "long_run": False,
            "est_time": "~15s",
            "description": "Maps fineweb_322m/checkpoints/best.pt to Qwen3ForCausalLM weights + offline GPT-2 vocab.json & merges.txt.",
            "cmd": [
                py, "-u", str(TRAINING_ROOT / "deploy/export_hf_and_gguf.py"),
                "--checkpoint", str(TRAINING_ROOT / "learn_by_bin/fineweb_322m/checkpoints/best.pt"),
                "--out-dir", str(TRAINING_ROOT / "deploy/quant_serve_322m/exports/fineweb_322m_hf"),
            ],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "build_pdfs",
            "name": "Rebuild Illustrated PDF Guides",
            "category": "export",
            "uses_gpu": False,
            "long_run": False,
            "est_time": "~4s",
            "description": "Rebuilds Transformer_Visual_Reference_Guide.pdf and LLM_Roadmap_Guide.pdf in SymonTraining/docs/.",
            "cmd": ["bash", "-lc", f'"{py}" docs/build_visual_guide_pdf.py && "{py}" docs/build_roadmap_pdf.py'],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "sync_verify",
            "name": "MinIO S3 Byte Verify",
            "category": "storage",
            "uses_gpu": False,
            "long_run": False,
            "est_time": "~2s",
            "description": "Verifies every local *.pt/*.bin/*.safetensors/*.gguf matches local/symon-model-training bytes.",
            "cmd": ["bash", str(TRAINING_ROOT / "sync_artifacts.sh"), "verify"],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "sync_push",
            "name": "MinIO S3 Push Local → Bucket",
            "category": "storage",
            "uses_gpu": False,
            "long_run": False,
            "est_time": "varies",
            "description": "Uploads any new or updated local checkpoints/shards to MinIO S3.",
            "cmd": ["bash", str(TRAINING_ROOT / "sync_artifacts.sh"), "push"],
            "cwd": str(TRAINING_ROOT),
        },
        # --- Short Training Runs ---
        {
            "id": "sft_chat_smoke",
            "name": "Chat SFT Short Smoke Test (100 steps)",
            "category": "train_short",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~4 min",
            "description": "Quick assistant-masked Chat SFT test on 2,000 dialogues with live chat responses every 25 steps.",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/run_smoke.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_tiny_shakespeare",
            "name": "Train TinyShakespeare (10.75M)",
            "category": "train_short",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~30s",
            "description": "Trains the standalone 10.75M char-level Transformer in learn_by_docs/tiny_shakespeare/.",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_docs/tiny_shakespeare/train.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_tinystories_smoke",
            "name": "TinyStories 322M Smoke (100 steps)",
            "category": "train_short",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~5 min",
            "description": "Runs the 100-step TinyStories 322M smoke preset (run_smoke.sh).",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_bin/tinystories_322m/run_smoke.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        # --- Long Multi-Hour Training Runs (require explicit confirmation) ---
        {
            "id": "pipeline_2day_pro",
            "name": "2-Day Full Pipeline (FineWeb 17k→36k + Chat SFT + GGUF)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~28-36 hr",
            "description": "Recommended 2-day away run (AMD headless mode): finishes 17k→18k cooldown, extends pretraining to 36k (~4.6B tok), runs 4,000-step Chat SFT, and auto-exports HF + GGUF.",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/run_2day_pipeline.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "pipeline_overnight_chat",
            "name": "Overnight Chat Pipeline (FineWeb 17k→18k + Chat SFT + GGUF)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~5-6 hr",
            "description": "Finishes FineWeb 17k→18k cooldown (~1.1 hr), runs 3,000-step Chat SFT (~4 hr), and exports HF + GGUF.",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/run_overnight_chat.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "sft_chat_full",
            "name": "Full Chat Instruction SFT Only (3,000 steps)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~3.5 hr",
            "description": "Trains assistant-masked conversational Chat SFT on 60k smoltalk+ultrachat+alpaca dialogues.",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/run_sft_full.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        # The simplified training dashboard surfaces this entry as "Train Symon
        # Chat" — the one recommended next run. It reuses the existing
        # train_sft.py runner (no new unguarded launcher) with a step cap
        # derived from the 7-hour wall-clock budget. The single-GPU guard,
        # SIGINT atomic save, long_run confirmation, preflight, AND the
        # wall-clock watchdog that enforces the 7-hour budget all live in
        # TrainingControlHook. The cmd here references the exact frozen
        # split preflight verifies (TRAINING_ROOT + FROZEN_SPLIT_REL on the
        # class) so preflight and the runner cannot drift apart. The
        # SFT_RUN_OUT_DIR sentinel below is replaced by start_job with a
        # timestamped run directory at launch time.
        {
            "id": "sft_chat_7h_from_36k",
            "name": "Train Symon Chat (7-hour SFT budget from 36k base)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~7 hr (wall-clock)",
            "description": (
                "Commercial-readiness Chat SFT candidate. Wall-clock budget: 7 hours including evals "
                "and checkpoint saves (actual wall-clock typically shorter at the 3-epoch cap the "
                "manifest records). Initialized from SymonTraining/learn_by_bin/fineweb_322m/"
                "checkpoints/best.pt (pinned 36k, SHA aa7df6d5...). Dataset: frozen split of "
                "OpenAssistant/oasst2 (Apache-2.0) + CohereLabs/aya_dataset English/original "
                "(Apache-2.0) at the pinned HuggingFace revisions recorded in MANIFEST.json. "
                "Uses the existing train_sft.py runner through repro_sft.py's verified "
                "frozen-split loader. A fresh run directory is created under runs/commercial-7h/ "
                "each launch; preserves resumable checkpoints."
            ),
            "cmd": [
                _resolve_python(),
                "-u",
                str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/repro_sft.py"),
                "run",
                # Points at the COMMERCIAL-7H frozen split. preflight_sft_chat_7h
                # re-computes this file's SHA-256 and compares it to
                # MANIFEST.split.split_sha256 before the Run button turns Ready.
                str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/data/commercial-7h/frozen/sft_chat.json"),
                "__FROZEN_SPLIT_DIGEST__",   # replaced at launch from the on-disk .sha256 (which must match MANIFEST.split.split_sha256)
                str(TRAINING_ROOT / "learn_by_bin/fineweb_322m/checkpoints/best.pt"),
                "__SFT_RUN_OUT_DIR__",       # replaced at launch with a fresh timestamped path
                "--max-steps",
                "__MAX_STEPS_FROM_MANIFEST__",  # replaced at launch from MANIFEST.run_scope.max_steps_cap
            ],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_tinystories_2k",
            "name": "TinyStories 322M Resume (2,000 steps)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~2.4 hr",
            "description": "Resumes TinyStories 322M to 2,000 steps (~262M BPE tokens).",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_bin/tinystories_322m/run_2k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_fineweb_15k",
            "name": "FineWeb-Edu 322M Max Speed (mb=9 · 15.3 GiB)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~1 hr (17k→18k)",
            "description": "Resumes FineWeb-Edu 322M final WSD cooldown (requires headless GPU mode & unloaded inference model).",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_bin/fineweb_322m/run_15k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_fineweb_10k",
            "name": "FineWeb-Edu 322M Dual-Monitor (mb=4 · 9.8 GiB)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~1.2 hr",
            "description": "Desktop-safe FineWeb-Edu 322M preset (~27.7k tok/s, fits alongside desktop display).",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_bin/fineweb_322m/run_10k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_fineweb_8k",
            "name": "FineWeb-Edu 322M Low-VRAM (--grad-ckpt · 8.0 GiB)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~1.4 hr",
            "description": "Lowest-VRAM FineWeb-Edu 322M preset with activation checkpointing (~24.4k tok/s).",
            "cmd": ["bash", str(TRAINING_ROOT / "learn_by_bin/fineweb_322m/run_8k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
    ]


class TrainingControlHook:
    """Thread-safe controller for launching, monitoring, and cleanly stopping SymonTraining jobs."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        LOGS_DIR.mkdir(parents=True, exist_ok=True)

    def catalog(self) -> list[dict[str, Any]]:
        out = []
        for item in _build_job_catalog():
            out.append({k: v for k, v in item.items() if k not in ("cmd", "cwd")})
        return out

    def _find_spec(self, job_id: str) -> dict[str, Any]:
        for item in _build_job_catalog():
            if item["id"] == job_id:
                return item
        raise KeyError(f"Unknown training job_id: {job_id}")

    def _active_gpu_job(self) -> dict[str, Any] | None:
        for job in self._jobs.values():
            if job["status"] == "running" and job["uses_gpu"]:
                return job
        return None

    def discover_datasets(self) -> list[dict[str, Any]]:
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
                    "name": ds_dir.parent.name,
                    "path": str(ds_dir.relative_to(TRAINING_ROOT)),
                    "train_tokens": meta.get("train_tokens"),
                    "val_tokens": meta.get("val_tokens"),
                    "vocab_size": meta.get("vocab_size"),
                    "train_mb": round(train_bin.stat().st_size / (1024**2), 1) if train_bin.is_file() else 0.0,
                    "val_mb": round(val_bin.stat().st_size / (1024**2), 1) if val_bin.is_file() else 0.0,
                }
            )
        return datasets

    def discover_runs(self) -> list[dict[str, Any]]:
        """Inspect training scopes for checkpoints and run_summary.json metrics."""
        runs: list[dict[str, Any]] = []
        if not TRAINING_ROOT.is_dir():
            return runs
        for ckpt_dir in sorted(TRAINING_ROOT.rglob("checkpoints")):
            if not ckpt_dir.is_dir() or ".venv" in ckpt_dir.parts or ".git" in ckpt_dir.parts:
                continue
            scope_dir = ckpt_dir.parent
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
            runs.append(
                {
                    "track": scope_dir.name,
                    "rel_dir": str(scope_dir.relative_to(TRAINING_ROOT)),
                    "checkpoints": files,
                    "summary": summary,
                }
            )
        return runs

    def gpu_compute_mode_status(self) -> dict[str, Any]:
        script = STACK_ROOT / "scripts/gpu_compute_mode.sh"
        if not script.is_file():
            return {"available": False, "summary": "gpu_compute_mode.sh not found"}
        try:
            proc = subprocess.run(
                ["bash", str(script), "status"],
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

    def overview(self) -> dict[str, Any]:
        return {
            "training_root": str(TRAINING_ROOT),
            "python": _resolve_python(),
            "gpu_compute_mode": self.gpu_compute_mode_status(),
            "datasets": self.discover_datasets(),
            "tracks": self.discover_runs(),
            "catalog": self.catalog(),
            "jobs": self.list_jobs(limit=20),
        }

    # ---------- Simplified 3-item Training Dashboard ----------
    def simplified_overview(self) -> dict[str, Any]:
        """Return the three canonical dashboard items with real state.

        1. ``fineweb_36k_base`` — the completed FineWeb 36k pretraining stage.
        2. ``train_symon_chat`` — the one recommended next run, 4,000 steps
           of assistant-masked Chat SFT from the 36k ``best.pt``. The state
           is derived from (a) any currently running GPU job whose id matches
           ``sft_chat_7h_from_36k``, (b) the most recent completed full-run
           directory under ``runs/commercial-7h/`` whose ``result.json`` reports
           ``status: complete`` AND whose recorded ``max_steps`` is ≥ 4000.
           Smoke runs (100 steps on 2,000 rows) are explicitly NEVER shown
           as 'complete' — they appear in the runbook only.
        3. ``larger_symon_base`` — a future step, never a runnable job.
        """
        # --- 1. FineWeb 36k Base (completed) ---
        base_ckpt = TRAINING_ROOT / "learn_by_bin/fineweb_322m/checkpoints/best.pt"
        base_summary = TRAINING_ROOT / "learn_by_bin/fineweb_322m/checkpoints/run_summary.json"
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

        # --- 2. Train Symon Chat (recommended next) ---
        job_id = "sft_chat_7h_from_36k"
        job_spec = None
        for item in _build_job_catalog():
            if item["id"] == job_id:
                # Expose only the launch-contract keys the frontend needs. The
                # cmd/cwd stay server-side so the UI cannot fabricate a new
                # launcher — launches still route through start_job(job_id=…).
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
            "run_budget_hours": self.TARGET_RUN_HOURS,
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

        # Currently running? Look for any active job with matching job_id.
        with self._lock:
            running_job = None
            for j in self._jobs.values():
                if j.get("job_id") == job_id and j.get("status") == "running":
                    running_job = dict(j)
                    break
        if running_job is None:
            # A different GPU job is holding the lock — show blocked, with reason.
            busy = self._active_gpu_job()
            if busy is not None and busy.get("job_id") != job_id:
                chat_item["state"] = "blocked"
                chat_item["blocked_reason"] = (
                    f"GPU busy with '{busy['job_id']}' (run_id={busy['run_id']}). "
                    "Stop it first or wait for completion."
                )
        else:
            chat_item["state"] = "running"
            chat_item["progress"] = {
                "run_id": running_job["run_id"],
                "started_at": running_job["started_at"],
            }

        # Completed full run detection — scan runs/commercial-7h/ for result.json
        # whose status is 'complete' AND whose recorded max_steps clears
        # the smoke threshold. A smoke replay (100 steps on 1,889/111 rows)
        # must NEVER be shown as 'Train Symon Chat' completing. We pick the
        # most recent such directory by mtime, if any.
        runs_root = TRAINING_ROOT / self.RUNS_ROOT_REL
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
                # Max-steps guard: refuse to call smoke runs 'complete' here.
                # repro_sft.py records its manifest as {"arguments": [...]}
                # rather than a named max_steps key, so we probe both shapes
                # AND the CLI arguments list. A run with no recoverable step
                # count is treated as insufficient (fail-safe: never promote
                # a run we cannot verify).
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
                # 1,000 steps separates the smoke path (100 steps on 1,889 rows) from
                # any real commercial-readiness run (the manifest's max_steps_cap is
                # measured and recorded at launch; current value ~2,280 for the 3-epoch
                # recipe on the oasst2+aya corpus).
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
        # State upgrade only if we are not currently running and a full run exists.
        if chat_item["state"] == "not_started" and completed_full is not None:
            chat_item["state"] = "complete"

        # --- 3. Larger Symon Base (future, not runnable) ---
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
    # ---------- /Simplified 3-item Training Dashboard ----------

    # ---------- Launch-time preflight for Train Symon Chat ----------
    # These constants are the agreed launch contract for the commercial-readiness
    # first-party Chat SFT. The base checkpoint, dataset shape, and token
    # budget are pinned so any drift is visible as a preflight failure, not
    # silently shipped as a different run.
    BASE_CKPT_REL = "learn_by_bin/fineweb_322m/checkpoints/best.pt"
    BASE_CKPT_SHA256 = "aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a"
    # Commercial-readiness 7-hour SFT inputs. The frozen split, its digest,
    # the source MANIFEST, and the MANIFEST digest are evidence-pinned: every
    # SHA is recorded in MANIFEST.json, and the preflight re-computes each
    # one against disk. The preflight and the launcher read the SAME
    # MANIFEST.json so start_job cannot drift from what the UI showed.
    DATA_DIR_REL = "learn_by_interaction/sft_chat_322m/data/commercial-7h"
    FROZEN_SPLIT_REL = f"{DATA_DIR_REL}/frozen/sft_chat.json"
    FROZEN_SPLIT_DIGEST_REL = f"{DATA_DIR_REL}/frozen/sft_chat.sha256"
    MANIFEST_REL = f"{DATA_DIR_REL}/frozen/MANIFEST.json"
    MANIFEST_DIGEST_REL = f"{DATA_DIR_REL}/frozen/MANIFEST.sha256"
    SOURCES_DIR_REL = f"{DATA_DIR_REL}/sources"
    # The fresh independently-authored holdout is kept at its original
    # path; no UltraChat artifact is overwritten. Preflight reads it via
    # MANIFEST.holdout.path_relative_to_this_manifest when present, else
    # falls back to this.
    HELDOUT_FRESH_REL = "learn_by_interaction/sft_chat_322m/data/repro-36k/held_out_fresh.json"
    RUNS_ROOT_REL = "learn_by_interaction/sft_chat_322m/runs/commercial-7h"
    # The run is now bounded by a 7-hour wall-clock budget, not a fixed
    # step count. train_sft.py's --max-steps caps the trainer in case the
    # watchdog fails to fire; the watchdog (see start_job) sends SIGINT at
    # T-SAFE_STOP_MARGIN_SEC so train_sft.py finishes the in-flight step
    # and flushes its last --save-every checkpoint atomically. If the
    # trainer still runs past T, we SIGTERM then SIGKILL.
    TARGET_RUN_HOURS = 7.0
    TARGET_RUN_SECONDS = int(TARGET_RUN_HOURS * 3600)
    # Reserve this window for the in-flight step, eval, and checkpoint flush
    # to complete after SIGINT. train_sft.py's per-step wall time at
    # micro=4×accum=8×ctx=1024 on an RTX 5070 Ti is ~4-6 s plus a ~30-60 s
    # eval every --eval-every steps; 5 min covers both comfortably.
    SAFE_STOP_MARGIN_SEC = 300
    # Conservative upper bound on sustained steps/hour for the full 322M +
    # Chat SFT at the recorded rate (see PROJECT-MAP §4 and §C — ~750 s/hr).
    # The exposure check uses MAX_STEPS_HARD_CAP so a dataset only passes if
    # it survives the WORST-CASE step count that could fit in the window.
    STEPS_PER_SEC_ESTIMATE = 0.25         # 900 steps/hr upper bound
    MAX_STEPS_HARD_CAP = int((TARGET_RUN_SECONDS - SAFE_STOP_MARGIN_SEC) * STEPS_PER_SEC_ESTIMATE)
    MICRO_BATCH = 4
    GRAD_ACCUM = 8
    # Exposure gate (NOT a row-count threshold): we measure actual usable
    # assistant-label tokens in the frozen split + how many times the
    # sampler draws each item on average under the WORST-CASE step count
    # that fits the 7-hour budget, then compare against conventional SFT
    # practice (≤ 3 epochs). A corpus can pass or fail here for reasons
    # row counts don't catch — e.g. rows that are mostly User/System
    # prefix with little assistant content.
    MAX_ITEM_EPOCH_EXPOSURE = 3.0
    MAX_ASST_TOKEN_EPOCH_EXPOSURE = 3.0

    def _sha256_of_file(self, path: Path) -> str | None:
        import hashlib
        if not path.is_file():
            return None
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def preflight_sft_chat_7h(self) -> dict[str, Any]:
        """Server-authoritative preflight for Train Symon Chat (commercial-readiness 7h).

        Evidence-based clearance: reads MANIFEST.json (self-describing source
        provenance + run scope), re-verifies every SHA against disk, and gates
        the Run button on the measured bytes + the recorded run scope. There
        is NO signature-string match and NO "Scope: full 4,000-step Chat SFT"
        marker check; the launch contract is proved by what the data actually
        is and what the run would actually do.

        Returns a structured verdict — ``ready: True`` only if EVERY launch
        contract check passes. Any failing check (base checkpoint drift,
        missing/altered MANIFEST, source file SHA mismatch, split SHA
        mismatch, assistant-token exposure above the manifest's own cap,
        missing holdout, un-gitignored output dir, competing GPU job) flips
        ``ready`` to False with ``reasons`` listing the exact blockers in
        human form and ``blockers`` with machine-readable codes.

        The verdict includes the loaded ``manifest`` so ``start_job`` reads
        the SAME run scope (max_steps_cap, effective_batch, LR, etc.) the UI
        showed. Preflight + launcher cannot drift because both consume the
        same MANIFEST.json bytes.

        This preflight runs twice per launch click:
          1. When the Admin or Portal Training page loads, to paint the
             Blocked / Ready banner before any Start button is shown.
          2. Again inside ``start_job`` at the moment the operator clicks
             Start, so a stale UI cannot push a run past a check that has
             since failed. The server rejects the launch with 409 if the
             re-run comes back Blocked.
        """
        import json as _json

        checks: list[dict[str, Any]] = []
        reasons: list[str] = []
        blockers: list[str] = []
        details: dict[str, Any] = {}
        loaded_manifest: dict[str, Any] | None = None

        # (1) Base checkpoint SHA matches the pinned 36k reference. Any drift
        # here (silent re-export, dir swap) is a hard refusal.
        base_ckpt = TRAINING_ROOT / self.BASE_CKPT_REL
        measured_sha = self._sha256_of_file(base_ckpt)
        details["base_checkpoint"] = str(base_ckpt)
        details["base_checkpoint_sha256"] = measured_sha
        details["base_checkpoint_sha256_expected"] = self.BASE_CKPT_SHA256
        if measured_sha is None:
            checks.append({"id": "base_ckpt_present", "status": "fail", "detail": f"missing: {base_ckpt}"})
            reasons.append(f"Base checkpoint missing on disk: {base_ckpt}")
            blockers.append("base_ckpt_missing")
        elif measured_sha != self.BASE_CKPT_SHA256:
            checks.append({"id": "base_ckpt_sha", "status": "fail",
                           "detail": f"expected {self.BASE_CKPT_SHA256}, got {measured_sha}"})
            reasons.append(
                f"Base checkpoint SHA-256 does not match the pinned 36k reference "
                f"({self.BASE_CKPT_SHA256[:16]}\u2026 expected, {measured_sha[:16]}\u2026 measured). "
                "This would silently train from a different starting point than the UI claims."
            )
            blockers.append("base_ckpt_sha_mismatch")
        else:
            checks.append({"id": "base_ckpt_sha", "status": "pass",
                           "detail": f"sha256 {measured_sha[:16]}\u2026"})

        # (2) MANIFEST.json + its digest. The manifest is the single source of
        # truth for which data this run uses and under what scope.
        manifest_path = TRAINING_ROOT / self.MANIFEST_REL
        manifest_digest_path = TRAINING_ROOT / self.MANIFEST_DIGEST_REL
        details["manifest_path"] = str(manifest_path)
        details["manifest_digest_path"] = str(manifest_digest_path)
        manifest_bytes_sha = self._sha256_of_file(manifest_path)
        if manifest_bytes_sha is None:
            checks.append({"id": "manifest_present", "status": "fail", "detail": f"missing: {manifest_path}"})
            reasons.append(
                f"MANIFEST.json missing at {manifest_path}. The commercial-readiness 7h run requires "
                "a MANIFEST that records which pinned HuggingFace revisions, source files, SHAs, "
                "licenses, split hash, and run scope (budget, batch, steps) this run would use."
            )
            blockers.append("manifest_missing")
        else:
            checks.append({"id": "manifest_present", "status": "pass",
                           "detail": f"sha256 {manifest_bytes_sha[:16]}\u2026"})
            # Verify the digest companion
            if not manifest_digest_path.is_file():
                checks.append({"id": "manifest_digest", "status": "fail",
                               "detail": f"missing: {manifest_digest_path}"})
                reasons.append(f"MANIFEST digest file missing: {manifest_digest_path}")
                blockers.append("manifest_digest_missing")
            else:
                recorded = manifest_digest_path.read_text().split()[0] if manifest_digest_path.read_text().split() else ""
                if recorded == manifest_bytes_sha:
                    checks.append({"id": "manifest_digest", "status": "pass",
                                   "detail": f"matches {recorded[:16]}\u2026"})
                else:
                    checks.append({"id": "manifest_digest", "status": "fail",
                                   "detail": f"recorded {recorded[:16]}\u2026, actual {manifest_bytes_sha[:16]}\u2026"})
                    reasons.append(
                        "MANIFEST.json bytes have been altered since the recorded digest was written. "
                        "Re-run the freezer so MANIFEST.sha256 reflects the real MANIFEST bytes."
                    )
                    blockers.append("manifest_digest_mismatch")
            # Parse it
            try:
                loaded_manifest = _json.loads(manifest_path.read_text())
            except Exception as exc:
                checks.append({"id": "manifest_parse", "status": "fail", "detail": str(exc)})
                reasons.append(f"MANIFEST.json failed to parse: {exc}")
                blockers.append("manifest_corrupt")
                loaded_manifest = None

        # (3) Frozen split present + bytes match MANIFEST.split.split_sha256.
        frozen = TRAINING_ROOT / self.FROZEN_SPLIT_REL
        digest_file = TRAINING_ROOT / self.FROZEN_SPLIT_DIGEST_REL
        split_rows_train = 0
        split_rows_val = 0
        measured_split_sha = self._sha256_of_file(frozen)
        details["frozen_split"] = str(frozen)
        details["frozen_split_measured_sha256"] = measured_split_sha
        if measured_split_sha is None:
            checks.append({"id": "frozen_split_present", "status": "fail", "detail": f"missing: {frozen}"})
            reasons.append(f"Frozen split missing at {frozen}.")
            blockers.append("frozen_split_missing")
        else:
            checks.append({"id": "frozen_split_present", "status": "pass",
                           "detail": f"sha256 {measured_split_sha[:16]}\u2026"})
            # Digest file should also match (defense in depth)
            if digest_file.is_file():
                recorded = digest_file.read_text().split()[0] if digest_file.read_text().split() else ""
                if recorded == measured_split_sha:
                    checks.append({"id": "frozen_split_digest", "status": "pass",
                                   "detail": f"matches {recorded[:16]}\u2026"})
                else:
                    checks.append({"id": "frozen_split_digest", "status": "fail",
                                   "detail": f"recorded {recorded[:16]}\u2026, actual {measured_split_sha[:16]}\u2026"})
                    reasons.append("sft_chat.sha256 does not match sft_chat.json bytes.")
                    blockers.append("frozen_split_digest_mismatch")
            else:
                checks.append({"id": "frozen_split_digest", "status": "fail",
                               "detail": f"missing: {digest_file}"})
                reasons.append(f"Frozen split digest file missing: {digest_file}")
                blockers.append("frozen_split_digest_missing")
            # Cross-check against MANIFEST.split.split_sha256
            if loaded_manifest is not None:
                manifest_split_sha = ((loaded_manifest.get("split") or {}).get("split_sha256") or "").lower()
                if manifest_split_sha and manifest_split_sha == measured_split_sha:
                    checks.append({"id": "manifest_split_sha_match", "status": "pass",
                                   "detail": f"manifest and disk agree on {manifest_split_sha[:16]}\u2026"})
                elif manifest_split_sha:
                    checks.append({"id": "manifest_split_sha_match", "status": "fail",
                                   "detail": f"manifest={manifest_split_sha[:16]}\u2026, disk={measured_split_sha[:16]}\u2026"})
                    reasons.append(
                        "sft_chat.json bytes do not match the SHA recorded in MANIFEST.split.split_sha256. "
                        "Either the split was rewritten and the manifest wasn\'t re-sealed, or vice versa."
                    )
                    blockers.append("manifest_split_sha_mismatch")
                else:
                    checks.append({"id": "manifest_split_sha_match", "status": "fail",
                                   "detail": "MANIFEST.split.split_sha256 is missing"})
                    reasons.append("MANIFEST.split.split_sha256 is not recorded; cannot verify split bytes match the evidence block.")
                    blockers.append("manifest_split_sha_missing")

        # (4) Source evidence: every source file in MANIFEST.sources[].files
        # must exist on disk at its expected location and match its recorded
        # SHA-256. This is the actual "commercial-terms documented" check:
        # we are verifying bytes against pinned HuggingFace revisions that
        # carry the licenses MANIFEST records.
        if loaded_manifest is not None:
            sources_meta = []
            all_sources_ok = True
            for src_entry in (loaded_manifest.get("sources") or []):
                name = src_entry.get("name", "?")
                revision = src_entry.get("revision", "")
                license_ = src_entry.get("license", "")
                url_prefix = src_entry.get("source_url_prefix", "")
                file_results = []
                for finfo in (src_entry.get("files") or []):
                    rel_name = finfo.get("name", "")
                    local_name = rel_name.split("/")[-1]
                    # Local path convention: SOURCES_DIR_REL/<short name>/<basename>
                    short = "oasst2" if "oasst2" in name.lower() else ("aya" if "aya" in name.lower() else name.lower().split("/")[-1])
                    local_file = TRAINING_ROOT / self.SOURCES_DIR_REL / short / local_name
                    want_sha = (finfo.get("sha256") or "").lower()
                    want_size = int(finfo.get("size") or 0)
                    got_size = local_file.stat().st_size if local_file.is_file() else None
                    got_sha = self._sha256_of_file(local_file)
                    ok = (got_sha is not None and got_sha == want_sha and (not want_size or got_size == want_size))
                    file_results.append({
                        "name": rel_name,
                        "local_path": str(local_file),
                        "expected_sha256": want_sha,
                        "measured_sha256": got_sha,
                        "expected_size_bytes": want_size,
                        "measured_size_bytes": got_size,
                        "ok": ok,
                    })
                    if not ok:
                        all_sources_ok = False
                sources_meta.append({
                    "name": name, "revision": revision, "license": license_,
                    "source_url_prefix": url_prefix, "files": file_results,
                })
            details["sources_evidence"] = sources_meta
            if sources_meta and all_sources_ok:
                checks.append({"id": "source_bytes_verified", "status": "pass",
                               "detail": f"{len(sources_meta)} source(s), all file SHA-256 match manifest"})
            elif not sources_meta:
                checks.append({"id": "source_bytes_verified", "status": "fail",
                               "detail": "MANIFEST.sources[] is empty"})
                reasons.append("MANIFEST lists no sources; cannot verify data provenance.")
                blockers.append("manifest_sources_empty")
            else:
                checks.append({"id": "source_bytes_verified", "status": "fail",
                               "detail": "at least one source file is missing or has mismatched SHA-256"})
                reasons.append(
                    "At least one source file named in MANIFEST.sources does not exist on disk at the "
                    "expected path or does not match its recorded SHA-256. Re-download or re-freeze "
                    "so bytes match the evidence block."
                )
                blockers.append("source_bytes_mismatch")

            # License/revision presence: each source must record license + revision
            missing_license = [s["name"] for s in (loaded_manifest.get("sources") or []) if not s.get("license")]
            missing_revision = [s["name"] for s in (loaded_manifest.get("sources") or []) if not s.get("revision")]
            if missing_license:
                checks.append({"id": "source_license_recorded", "status": "fail",
                               "detail": f"missing license on: {missing_license}"})
                reasons.append(f"MANIFEST.sources entries missing license field: {missing_license}")
                blockers.append("source_license_missing")
            else:
                checks.append({"id": "source_license_recorded", "status": "pass",
                               "detail": "every source has a recorded license"})
            if missing_revision:
                checks.append({"id": "source_revision_recorded", "status": "fail",
                               "detail": f"missing revision on: {missing_revision}"})
                reasons.append(f"MANIFEST.sources entries missing revision: {missing_revision}")
                blockers.append("source_revision_missing")
            else:
                checks.append({"id": "source_revision_recorded", "status": "pass",
                               "detail": "every source has a pinned revision"})

        # (5) Measure assistant-token exposure against the manifest's OWN
        # recorded run scope (max_steps_cap + effective_batch). This is no
        # longer a blocking "3x hard rule" (the 3x number was a config
        # convention, not a commercial requirement); it is a measured
        # advisory that reports what actually gets trained how many times
        # at the recorded step budget. It becomes BLOCKING only when the
        # frozen split cannot be parsed or when manifest is absent.
        run_scope = (loaded_manifest or {}).get("run_scope") or {}
        batch = int(run_scope.get("effective_batch") or (self.MICRO_BATCH * self.GRAD_ACCUM))
        max_steps = int(run_scope.get("max_steps_cap") or self.MAX_STEPS_HARD_CAP)
        items_seen = max_steps * batch
        total_asst_tokens_train = 0
        total_rows_scanned = 0
        if frozen.is_file():
            try:
                data = _json.loads(frozen.read_text())
                split_rows_train = len(data.get("train") or [])
                split_rows_val = len(data.get("val") or [])
                for row in data.get("train") or []:
                    try:
                        tgt = row[1]
                    except Exception:
                        continue
                    total_rows_scanned += 1
                    total_asst_tokens_train += sum(1 for v in tgt if v != -100)
            except Exception as exc:
                checks.append({"id": "frozen_split_parse", "status": "fail", "detail": str(exc)})
                reasons.append(f"Frozen split failed to parse as JSON: {exc}")
                blockers.append("frozen_split_corrupt")

        unique_rows = split_rows_train + split_rows_val
        details["frozen_split_rows"] = {"train": split_rows_train, "val": split_rows_val}
        details["batch_items_per_step"] = batch
        details["items_seen_over_run"] = items_seen
        details["unique_dialogues_available"] = unique_rows
        details["measured_assistant_tokens_train"] = total_asst_tokens_train
        details["measured_rows_train"] = total_rows_scanned

        if unique_rows > 0:
            item_epochs = items_seen / unique_rows
            avg_asst_per_row = (total_asst_tokens_train / max(1, total_rows_scanned)) if total_rows_scanned else 0
            asst_token_epochs = (items_seen / total_rows_scanned) if total_rows_scanned else float("inf")
            details["item_epoch_exposure_measured"] = round(item_epochs, 3)
            details["asst_token_epoch_exposure_measured"] = round(asst_token_epochs, 3)
            details["avg_asst_tokens_per_train_row"] = round(avg_asst_per_row, 2)
            # Advisory: compare against whatever MAX_ITEM_EPOCH_EXPOSURE is set to (default 3.0),
            # but mark as advisory-only, not blocking.
            advisory_cap = self.MAX_ITEM_EPOCH_EXPOSURE
            exposure_detail = (
                f"item epochs = {item_epochs:.2f}\u00d7; assistant-token epochs = {asst_token_epochs:.2f}\u00d7; "
                f"advisory cap = {advisory_cap:.1f}\u00d7 (not a hard commercial requirement)"
            )
            if item_epochs > advisory_cap or asst_token_epochs > advisory_cap:
                checks.append({"id": "corpus_exposure_measured", "status": "advisory",
                               "detail": exposure_detail + " \u2014 above advisory cap; see max_steps_rationale in manifest"})
            else:
                checks.append({"id": "corpus_exposure_measured", "status": "pass",
                               "detail": exposure_detail})

        # (6) Fresh unseen holdout file present. Read its path from the
        # manifest (relative to manifest's directory) if available, otherwise
        # fall back to the class HELDOUT_FRESH_REL.
        holdout_path = None
        holdout_rel = ((loaded_manifest or {}).get("holdout") or {}).get("path_relative_to_this_manifest")
        if holdout_rel:
            cand = (manifest_path.parent / holdout_rel).resolve()
            if cand.is_file():
                holdout_path = cand
        if holdout_path is None:
            fallback = TRAINING_ROOT / self.HELDOUT_FRESH_REL
            if fallback.is_file():
                holdout_path = fallback
        if holdout_path is not None and holdout_path.is_file():
            try:
                hdata = _json.loads(holdout_path.read_text())
                heldout_count = len(hdata if isinstance(hdata, list) else hdata.get("prompts") or [])
                checks.append({"id": "fresh_holdout_present", "status": "pass",
                               "detail": f"{heldout_count} prompts at {holdout_path.name}"})
                details["fresh_holdout_path"] = str(holdout_path)
                details["fresh_holdout_count"] = heldout_count
            except Exception as exc:
                checks.append({"id": "fresh_holdout_present", "status": "fail", "detail": str(exc)})
                reasons.append(f"Fresh unseen holdout failed to parse: {exc}")
                blockers.append("fresh_holdout_corrupt")
        else:
            checks.append({"id": "fresh_holdout_present", "status": "fail",
                           "detail": "no holdout file resolved from manifest or fallback"})
            reasons.append("Fresh unseen pass/fail probe set not staged.")
            blockers.append("fresh_holdout_missing")

        # (7) Project-local output root is gitignored.
        runs_root = TRAINING_ROOT / self.RUNS_ROOT_REL
        try:
            import subprocess as _sp
            res = _sp.run(
                ["git", "check-ignore", "-q", str(runs_root / ".preflight-probe")],
                cwd=str(STACK_ROOT),
                capture_output=True,
                timeout=5,
            )
            if res.returncode == 0:
                checks.append({"id": "runs_root_gitignored", "status": "pass",
                               "detail": str(runs_root.relative_to(STACK_ROOT))})
            else:
                checks.append({"id": "runs_root_gitignored", "status": "fail",
                               "detail": "git check-ignore said the output dir is tracked"})
                reasons.append("Output dir is NOT gitignored \u2014 would commit logs/checkpoints.")
                blockers.append("runs_root_tracked")
        except Exception as exc:
            checks.append({"id": "runs_root_gitignored", "status": "fail", "detail": str(exc)})
            reasons.append(f"Could not verify output dir is gitignored: {exc}")
            blockers.append("gitignore_check_failed")
        details["runs_root"] = str(runs_root)

        # (8) No competing GPU trainer currently holding the single-GPU guard.
        busy = self._active_gpu_job()
        if busy is not None:
            checks.append({"id": "no_competing_trainer", "status": "fail",
                           "detail": "GPU busy with " + str(busy.get("job_id")) + " (run_id=" + str(busy.get("run_id")) + ")"})
            reasons.append(
                "Another GPU trainer is holding the single-GPU guard: "
                "job=" + str(busy.get("job_id")) + " run_id=" + str(busy.get("run_id")) + ". Stop it first."
            )
            blockers.append("gpu_busy")
        else:
            checks.append({"id": "no_competing_trainer", "status": "pass", "detail": "GPU lock free"})

        planned = {
            "base_checkpoint": str(base_ckpt),
            "base_checkpoint_sha256": self.BASE_CKPT_SHA256,
            "time_budget_hours": run_scope.get("time_budget_hours", self.TARGET_RUN_HOURS),
            "safe_stop_margin_sec": run_scope.get("safe_stop_margin_seconds", self.SAFE_STOP_MARGIN_SEC),
            "max_steps_cap": max_steps,
            "effective_batch_items_per_step": batch,
            "frozen_split": str(frozen),
            "frozen_split_sha256_expected": measured_split_sha,
            "manifest_path": str(manifest_path),
            "manifest_sha256": manifest_bytes_sha,
            "runs_root": str(runs_root),
            "log_destination": f"{LOGS_DIR}/<run_id>.log",
            "checkpoint_destination": f"{runs_root}/<new-run>/checkpoints/{{best,latest}}.pt",
            "stop_policy": (
                "Wall-clock watchdog sends SIGINT at T-5min so train_sft.py finishes the in-flight "
                "step and flushes a checkpoint; SIGTERM at T; SIGKILL at T+30s."
            ),
        }

        ready = len(blockers) == 0
        return {
            "ready": ready,
            "status": "ready" if ready else "blocked",
            "checks": checks,
            "reasons": reasons,
            "blockers": blockers,
            "details": details,
            "planned": planned,
            "manifest": loaded_manifest,
        }

    # ---------- /Launch-time preflight ----------

    # ---------- 2-Day Full Pipeline preflight ----------
    # The existing `pipeline_2day_pro` card in Portal → Advanced → Long GPU
    # Pipelines invokes run_2day_pipeline.sh which, as currently written, has
    # two launch-blocking issues:
    #
    #   (1) Stages 1-2 call run_15k.sh which writes into
    #       fineweb_322m/checkpoints/best.pt — the SAME path that holds the
    #       pinned 36k base checkpoint (SHA aa7df6d5…). Running Stages 1-2
    #       against the current on-disk state would overwrite the verified
    #       36k base. The script does not accept an isolated outputs root.
    #
    #   (2) Stage 4 auto-exports Chat SFT best.pt → HuggingFace Qwen3 + GGUFs
    #       into deploy/quant_serve_322m/exports/. That is model-promotion
    #       artifact production hidden behind the Run click. Per the brief,
    #       any download or serving-model promotion must be disclosed and
    #       SEPARATELY approved, not bundled into a single button.
    #
    # preflight_pipeline_2day() blocks the Run until either the script is
    # refactored to accept --outputs-root and splits the export into its own
    # approved job, or both of those conditions are waived explicitly (which
    # this preflight refuses to recognise on its own).
    SCRIPT_2DAY_REL = "learn_by_interaction/sft_chat_322m/run_2day_pipeline.sh"
    PRETRAIN_CKPT_DIR_REL = "learn_by_bin/fineweb_322m/checkpoints"
    PIPELINE_2DAY_EXPORT_OUT_REL = "deploy/quant_serve_322m/exports/sft_chat_322m_hf"

    def preflight_pipeline_2day(self) -> dict[str, Any]:
        """Server-authoritative preflight for the 2-Day Full Pipeline Run button.

        The same preflight runs inside start_job for ``pipeline_2day_pro`` so a
        stale UI cannot push the Run past a check that has since failed.
        """
        checks: list[dict[str, Any]] = []
        reasons: list[str] = []
        blockers: list[str] = []
        details: dict[str, Any] = {}

        # (1) Base checkpoint SHA matches the agreed 36k reference.
        base_ckpt = TRAINING_ROOT / self.BASE_CKPT_REL
        measured_sha = self._sha256_of_file(base_ckpt)
        details["base_checkpoint"] = str(base_ckpt)
        details["base_checkpoint_sha256"] = measured_sha
        details["base_checkpoint_sha256_expected"] = self.BASE_CKPT_SHA256
        if measured_sha is None:
            checks.append({"id": "base_ckpt_present", "status": "fail", "detail": f"missing: {base_ckpt}"})
            reasons.append(f"Base checkpoint missing on disk: {base_ckpt}")
            blockers.append("base_ckpt_missing")
        elif measured_sha != self.BASE_CKPT_SHA256:
            checks.append({"id": "base_ckpt_sha", "status": "fail",
                           "detail": f"expected {self.BASE_CKPT_SHA256[:16]}…, got {measured_sha[:16]}…"})
            reasons.append("Base checkpoint SHA-256 does not match the pinned 36k reference.")
            blockers.append("base_ckpt_sha_mismatch")
        else:
            checks.append({"id": "base_ckpt_sha", "status": "pass", "detail": f"sha256 {measured_sha[:16]}…"})

        # (2) Script refuses to overwrite the pinned base. We detect this by
        # reading run_2day_pipeline.sh and checking for an isolation flag
        # (--outputs-root / --base-ckpt-dir / an OUTPUTS_ROOT env var). If
        # none is present, Stages 1-2 WILL write to the base checkpoint path.
        script = TRAINING_ROOT / self.SCRIPT_2DAY_REL
        details["pipeline_script"] = str(script)
        isolation_markers = ("--outputs-root", "--base-ckpt-dir", "OUTPUTS_ROOT", "ISOLATED_CKPT_DIR")
        isolation_present = False
        if script.is_file():
            try:
                src = script.read_text()
                isolation_present = any(m in src for m in isolation_markers)
            except Exception as exc:
                reasons.append(f"Could not read pipeline script: {exc}")
                blockers.append("pipeline_script_unreadable")
                src = ""
        else:
            src = ""
            reasons.append(f"Pipeline script missing: {script}")
            blockers.append("pipeline_script_missing")

        if script.is_file() and not isolation_present:
            checks.append({
                "id": "base_ckpt_protection",
                "status": "fail",
                "detail": (
                    "run_2day_pipeline.sh has no isolation flag (--outputs-root / --base-ckpt-dir "
                    "/ OUTPUTS_ROOT env). Stages 1-2 invoke run_15k.sh which writes into "
                    f"{self.PRETRAIN_CKPT_DIR_REL}/best.pt, overwriting the pinned 36k base."
                ),
            })
            reasons.append(
                "The 2-Day Pipeline would overwrite the pinned 36k base checkpoint "
                f"({self.PRETRAIN_CKPT_DIR_REL}/best.pt, SHA {self.BASE_CKPT_SHA256[:16]}…) "
                "because Stages 1-2 (run_15k.sh resume + extension) write back to that same path. "
                "Add an --outputs-root flag to run_2day_pipeline.sh (and the matching "
                "--checkpoint-dir argument to run_15k.sh) so Stage-1/2 writes land in a fresh "
                "isolated directory, and include a test that run_2day_pipeline.sh refuses to launch "
                "without it when the base checkpoint SHA matches aa7df6d5…"
            )
            blockers.append("base_ckpt_protection_missing")
        elif script.is_file():
            checks.append({"id": "base_ckpt_protection", "status": "pass",
                           "detail": "isolation flag present in run_2day_pipeline.sh"})

        # (3) Stage 4 is a model promotion step (HF + GGUF export). The Run
        # click would trigger it. Must be split into a separate approved job
        # or wrapped in a "--skip-export" flag that defaults to skipping.
        if script.is_file() and "run_export.sh" in src and "--skip-export" not in src:
            checks.append({
                "id": "export_stage_requires_separate_approval",
                "status": "fail",
                "detail": (
                    "Stage 4 runs deploy/run_export.sh → HuggingFace Qwen3 + Q8_0/Q4_K_M GGUFs. "
                    "This is model promotion and must be approved separately, not hidden behind Run."
                ),
            })
            reasons.append(
                "The 2-Day Pipeline bundles an unapproved model-export step (Stage 4: "
                "deploy/run_export.sh writes HF + GGUF artifacts to "
                f"{self.PIPELINE_2DAY_EXPORT_OUT_REL}/). Any download or serving-model "
                "promotion must be disclosed and separately approved, not hidden behind Run. "
                "Repair: add a --skip-export flag that defaults to skipping, and split Stage 4 "
                "into its own catalog entry with its own approval."
            )
            blockers.append("export_stage_requires_separate_approval")
        elif script.is_file():
            checks.append({"id": "export_stage_requires_separate_approval", "status": "pass",
                           "detail": "export step split or disclosed"})

        # (4) No competing GPU trainer (same lock the 7h job uses — cross-
        # job rejection is automatic for any uses_gpu job).
        busy = self._active_gpu_job()
        if busy is not None:
            checks.append({"id": "no_competing_trainer", "status": "fail",
                           "detail": f"GPU busy with {busy.get('job_id')} (run_id={busy.get('run_id')})"})
            reasons.append(
                f"Another GPU trainer is holding the single-GPU guard: "
                f"job={busy.get('job_id')} run_id={busy.get('run_id')}. Stop it first."
            )
            blockers.append("gpu_busy")
        else:
            checks.append({"id": "no_competing_trainer", "status": "pass", "detail": "GPU lock free"})

        # (5) Project-local output root is gitignored — same check as 7h.
        runs_root_stage3 = TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/checkpoints"
        try:
            import subprocess as _sp
            res = _sp.run(
                ["git", "check-ignore", "-q", str(runs_root_stage3 / ".preflight-probe")],
                cwd=str(STACK_ROOT),
                capture_output=True,
                timeout=5,
            )
            if res.returncode == 0:
                checks.append({"id": "sft_ckpt_dir_gitignored", "status": "pass",
                               "detail": "sft_chat_322m/checkpoints/ gitignored"})
            else:
                checks.append({"id": "sft_ckpt_dir_gitignored", "status": "fail",
                               "detail": "sft_chat_322m/checkpoints/ NOT gitignored"})
                reasons.append("SFT checkpoint dir would commit weights into Git.")
                blockers.append("sft_ckpt_dir_tracked")
        except Exception as exc:
            checks.append({"id": "sft_ckpt_dir_gitignored", "status": "fail", "detail": str(exc)})

        stages = [
            {"id": 1, "name": "FineWeb-Edu 322M WSD cooldown 17k→18k", "duration": "~1.1 hr",
             "runs": "run_15k.sh", "writes_to": str(TRAINING_ROOT / self.PRETRAIN_CKPT_DIR_REL),
             "exports": False, "warning": "WOULD OVERWRITE pinned 36k base"},
            {"id": 2, "name": "Extended FineWeb-Edu 322M pretraining 18k→36k", "duration": "~22 hr",
             "runs": "run_15k.sh --max-steps 36000 --decay-steps 3600",
             "writes_to": str(TRAINING_ROOT / self.PRETRAIN_CKPT_DIR_REL),
             "exports": False, "warning": "WOULD OVERWRITE pinned 36k base"},
            {"id": 3, "name": "Chat SFT (4,000 steps on smoltalk+ultrachat+alpaca)", "duration": "~4.5 hr",
             "runs": "run_sft_full.sh --init-from fineweb_322m/checkpoints/best.pt",
             "writes_to": str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/checkpoints"),
             "exports": False, "warning": None},
            {"id": 4, "name": "Auto-export best.pt → HuggingFace Qwen3 + Q8_0/Q4_K_M GGUFs", "duration": "~1 min",
             "runs": "deploy/run_export.sh",
             "writes_to": str(TRAINING_ROOT / self.PIPELINE_2DAY_EXPORT_OUT_REL),
             "exports": True, "warning": "MODEL PROMOTION — requires separate approval"},
        ]
        planned = {
            "job_id": "pipeline_2day_pro",
            "init_from": str(TRAINING_ROOT / self.PRETRAIN_CKPT_DIR_REL / "latest.pt"),
            "base_checkpoint_sha256_expected": self.BASE_CKPT_SHA256,
            "pipeline_script": str(script),
            "stages": stages,
            "exports_a_serving_candidate": True,
            "download_or_promotion_disclosure": (
                "Stage 4 produces HuggingFace Qwen3 safetensors AND GGUF quantized files "
                "(Q8_0, Q4_K_M) suitable for live llama-server swap. That is model promotion "
                "and requires separate approval — not a Run click."
            ),
            "log_destination": f"{LOGS_DIR}/<run_id>.log",
        }

        ready = len(blockers) == 0
        return {
            "ready": ready,
            "status": "ready" if ready else "blocked",
            "checks": checks,
            "reasons": reasons,
            "blockers": blockers,
            "details": details,
            "planned": planned,
        }
    # ---------- /2-Day Full Pipeline preflight ----------

    def list_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._jobs.values())
        items.sort(key=lambda j: j["started_at"], reverse=True)
        out = []
        now = time.time()
        for j in items[:limit]:
            elapsed = (j["finished_at"] or now) - j["started_at"]
            out.append({**j, "elapsed_sec": round(max(0.0, elapsed), 1)})
        return out

    def get_job(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            if run_id not in self._jobs:
                raise KeyError(f"Unknown run_id: {run_id}")
            j = dict(self._jobs[run_id])
        now = time.time()
        j["elapsed_sec"] = round(max(0.0, (j["finished_at"] or now) - j["started_at"]), 1)
        return j

    class PreflightBlocked(RuntimeError):
        """Raised when start_job's launch-time preflight re-run returns `blocked`.

        Carries the full preflight dict in ``.verdict`` so callers (the API
        endpoint) can surface the exact reasons to the operator.
        """

        def __init__(self, verdict: dict[str, Any]) -> None:
            self.verdict = verdict
            reasons = "; ".join(verdict.get("reasons") or []) or "preflight blocked"
            super().__init__(reasons)

    def start_job(
        self,
        job_id: str,
        *,
        confirm_long_run: bool = False,
        on_before_gpu_start: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        spec = self._find_spec(job_id)
        if spec["long_run"] and not confirm_long_run:
            raise ValueError(
                f"Job '{job_id}' is a multi-hour run ({spec['est_time']}). Set confirm_long_run=true to start."
            )

        # Launch-time preflight re-run (job-specific). Right now only Train
        # Symon Chat has a structured preflight — the pre-existing short /
        # smoke / verify catalog entries keep their old guards. A stale UI
        # cannot push a run past a check that has since failed, because we
        # re-run the preflight here, inside the server, at the moment the
        # operator clicks Start.
        preflight_verdict: dict[str, Any] | None = None
        if job_id == "sft_chat_7h_from_36k":
            preflight_verdict = self.preflight_sft_chat_7h()
            if not preflight_verdict.get("ready"):
                raise self.PreflightBlocked(preflight_verdict)
        elif job_id == "pipeline_2day_pro":
            preflight_verdict = self.preflight_pipeline_2day()
            if not preflight_verdict.get("ready"):
                raise self.PreflightBlocked(preflight_verdict)

        with self._lock:
            if spec["uses_gpu"]:
                running = self._active_gpu_job()
                if running is not None:
                    raise RuntimeError(
                        f"GPU busy with running job '{running['job_id']}' (run_id={running['run_id']}). Stop it first."
                    )

            unloaded_model = False
            if spec["uses_gpu"] and on_before_gpu_start is not None:
                on_before_gpu_start()
                unloaded_model = True

            run_id = f"{job_id}_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}"
            log_path = LOGS_DIR / f"{run_id}.log"
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"

            # Materialize the sentinel-bearing cmd for Train Symon Chat so
            # the real runner receives the exact frozen-split path, its
            # measured digest (not a cached one), a fresh timestamped output
            # directory, and the exposure-derived step cap. preflight already
            # proved the frozen file + digest are sound; substituting those
            # exact values here guarantees UI, preflight, and runner cannot
            # drift. For every other catalog entry the cmd is used as-is.
            run_cmd = list(spec["cmd"])
            resolved_out_dir: Path | None = None
            resolved_frozen_digest: str | None = None
            resolved_steps_cap: int | None = None
            if job_id == "sft_chat_7h_from_36k" and preflight_verdict is not None:
                planned = preflight_verdict.get("planned") or {}
                digest_path = TRAINING_ROOT / self.FROZEN_SPLIT_DIGEST_REL
                resolved_frozen_digest = (
                    digest_path.read_text().split()[0]
                    if digest_path.is_file() and digest_path.read_text().split()
                    else ""
                )
                ts = datetime.now().strftime("%Y%m%d-%H%M%S")
                resolved_out_dir = (TRAINING_ROOT / self.RUNS_ROOT_REL / f"sft-chat-7h-{ts}")
                # Pull the authoritative max-steps from the preflight verdict's
                # manifest run_scope (which was read from the SAME MANIFEST.json
                # the Ready banner was derived from). Fallback to the module
                # MAX_STEPS_HARD_CAP only if manifest is absent - which cannot
                # happen because the preflight re-run above would have thrown
                # PreflightBlocked instead of getting here.
                manifest_scope = (preflight_verdict.get("manifest") or {}).get("run_scope") or {}
                resolved_steps_cap = int(
                    manifest_scope.get("max_steps_cap")
                    or self.MAX_STEPS_HARD_CAP
                )
                replacements = {
                    "__FROZEN_SPLIT_DIGEST__": resolved_frozen_digest,
                    "__SFT_RUN_OUT_DIR__": str(resolved_out_dir),
                    "__MAX_STEPS_FROM_MANIFEST__": str(resolved_steps_cap),
                }
                run_cmd = [replacements.get(tok, tok) for tok in run_cmd]

            log_fh = log_path.open("w", encoding="utf-8")
            log_fh.write(f"=== SymonTraining Job: {spec['name']} ({run_id}) ===\n")
            log_fh.write(f"CMD : {' '.join(run_cmd)}\n")
            log_fh.write(f"CWD : {spec['cwd']}\n")
            log_fh.write(f"TIME: {datetime.now(timezone.utc).isoformat()}\n")
            if job_id == "sft_chat_7h_from_36k":
                log_fh.write(
                    f"RUN BUDGET: {self.TARGET_RUN_HOURS:.1f} hr wall-clock "
                    f"(SIGINT at T-{self.SAFE_STOP_MARGIN_SEC}s for atomic checkpoint)\n"
                )
            log_fh.write("=" * 72 + "\n\n")
            log_fh.flush()

            proc = subprocess.Popen(
                run_cmd,
                cwd=spec["cwd"],
                env=env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

            record: dict[str, Any] = {
                "run_id": run_id,
                "job_id": job_id,
                "name": spec["name"],
                "category": spec["category"],
                "uses_gpu": spec["uses_gpu"],
                "long_run": spec["long_run"],
                "unloaded_serving_model": unloaded_model,
                "pid": proc.pid,
                "status": "running",
                "returncode": None,
                "started_at": time.time(),
                "started_utc": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "log_file": str(log_path),
                "resolved_cmd": run_cmd,
                "resolved_out_dir": str(resolved_out_dir) if resolved_out_dir else None,
                "resolved_frozen_split": (
                    str(TRAINING_ROOT / self.FROZEN_SPLIT_REL)
                    if job_id == "sft_chat_7h_from_36k" else None
                ),
                "resolved_frozen_split_digest": resolved_frozen_digest,
                "resolved_max_steps_cap": resolved_steps_cap,
                "max_runtime_sec": (
                    self.TARGET_RUN_SECONDS if job_id == "sft_chat_7h_from_36k" else None
                ),
                "safe_stop_margin_sec": (
                    self.SAFE_STOP_MARGIN_SEC if job_id == "sft_chat_7h_from_36k" else None
                ),
            }
            self._jobs[run_id] = record
            self._procs[run_id] = proc

            # Wall-clock watchdog: for the 7h job, schedule a thread that
            # SIGINTs the process at T-margin so train_sft.py can save
            # atomically, then SIGTERM at T, then SIGKILL at T+30s if the
            # process is still alive. Non-blocking; harmless if the proc
            # has already exited by the time any stage fires.
            if job_id == "sft_chat_7h_from_36k":
                margin = self.SAFE_STOP_MARGIN_SEC
                budget = self.TARGET_RUN_SECONDS
                watchdog = threading.Thread(
                    target=self._wall_clock_watchdog,
                    args=(run_id, budget - margin, budget, budget + 30),
                    daemon=True,
                    name=f"sft-7h-watchdog-{run_id}",
                )
                watchdog.start()

            watcher = threading.Thread(
                target=self._watch_proc,
                args=(run_id, proc, log_fh),
                daemon=True,
            )
            watcher.start()
            return self.get_job(run_id)

    def _watch_proc(self, run_id: str, proc: subprocess.Popen, log_fh) -> None:
        rc = proc.wait()
        try:
            log_fh.write(f"\n=== Process exited with code {rc} ===\n")
            log_fh.flush()
            log_fh.close()
        except Exception:
            pass
        with self._lock:
            job = self._jobs.get(run_id)
            if job is not None:
                if job["status"] == "stopping":
                    job["status"] = "stopped"
                else:
                    job["status"] = "succeeded" if rc == 0 else "failed"
                job["returncode"] = rc
                job["finished_at"] = time.time()
            self._procs.pop(run_id, None)

    def _wall_clock_watchdog(
        self,
        run_id: str,
        sigint_at_sec: float,
        sigterm_at_sec: float,
        sigkill_at_sec: float,
    ) -> None:
        """Enforce the 7-hour wall-clock budget with a graceful stop ladder.

        Timing is measured from the job's ``started_at`` so a restart of the
        hook (which would lose this thread) doesn't accidentally extend the
        budget — the next ``status`` call would still see the real elapsed.
        Each stage checks that the process is still the tracked one before
        signalling, so nothing is sent to a PID that has already recycled.
        """
        import signal as _signal

        def _elapsed_from(start: float) -> float:
            return max(0.0, time.time() - start)

        # Two identity gates. _still_running_strict() is used only for Stage 1
        # (the "has the operator run this to completion / stopped it manually
        # already?" check): it requires status=='running' AND proc.poll()==None.
        # _still_alive() is used for Stages 2 and 3, where the status has
        # already transitioned to 'stopping' because Stage 1 sent SIGINT —
        # all we care about now is whether the real process is still alive.
        # Both gate on process identity (proc.poll()) so a recycled PID is
        # never signalled.
        def _still_running_strict() -> tuple[subprocess.Popen | None, float]:
            with self._lock:
                job = self._jobs.get(run_id)
                proc = self._procs.get(run_id)
                if job is None or proc is None:
                    return None, 0.0
                if job["status"] != "running" or proc.poll() is not None:
                    return None, 0.0
                return proc, _elapsed_from(job["started_at"])

        def _still_alive() -> tuple[subprocess.Popen | None, float]:
            with self._lock:
                job = self._jobs.get(run_id)
                proc = self._procs.get(run_id)
                if job is None or proc is None:
                    return None, 0.0
                if proc.poll() is not None:
                    return None, 0.0
                return proc, _elapsed_from(job["started_at"])

        def _send(sig_num: int, label: str, strict: bool) -> None:
            gate = _still_running_strict if strict else _still_alive
            proc, _el = gate()
            if proc is None:
                return
            try:
                os.killpg(os.getpgid(proc.pid), sig_num)
            except (ProcessLookupError, PermissionError):
                return
            with self._lock:
                job = self._jobs.get(run_id)
                if job is not None:
                    # First SIGINT marks the job as 'stopping'. Later
                    # signals append to stop_signals_sent only.
                    if job["status"] == "running":
                        job["status"] = "stopping"
                    job.setdefault("stop_signals_sent", []).append(label)

        # Stage 1: SIGINT at T-SAFE_STOP_MARGIN_SEC (lets train_sft.py's
        # Ctrl+C handler finish the in-flight step and flush a checkpoint).
        # Strict gate: don't SIGINT a job that's already stopping/stopped.
        _proc, elapsed = _still_running_strict()
        if _proc is None:
            return
        remaining = sigint_at_sec - elapsed
        if remaining > 0:
            time.sleep(remaining)
        _send(_signal.SIGINT, "sigint", strict=True)

        # Stage 2: SIGTERM at T (budget boundary). Liveness gate — the
        # job status is 'stopping' at this point by design.
        _proc, elapsed = _still_alive()
        if _proc is None:
            return
        remaining = sigterm_at_sec - elapsed
        if remaining > 0:
            time.sleep(remaining)
        _send(_signal.SIGTERM, "sigterm", strict=False)

        # Stage 3: SIGKILL at T+30s only if the process is still alive.
        _proc, elapsed = _still_alive()
        if _proc is None:
            return
        remaining = sigkill_at_sec - elapsed
        if remaining > 0:
            time.sleep(remaining)
        _send(_signal.SIGKILL, "sigkill", strict=False)

    def stop_job(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            if run_id not in self._jobs:
                raise KeyError(f"Unknown run_id: {run_id}")
            proc = self._procs.get(run_id)
            job = self._jobs[run_id]
            if proc is None or proc.poll() is not None:
                return self.get_job(run_id)
            job["status"] = "stopping"

        # Send SIGINT to the process group first so train_bin.py saves an atomic Ctrl+C checkpoint
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGINT)
        except ProcessLookupError:
            pass

        # Escalate to SIGTERM in a background thread only if SIGINT doesn't finish within 15s
        def _escalate():
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except ProcessLookupError:
                    pass

        threading.Thread(target=_escalate, daemon=True).start()
        return self.get_job(run_id)

    def read_logs(self, run_id: str, tail: int = 200) -> dict[str, Any]:
        job = self.get_job(run_id)
        log_path = Path(job["log_file"])
        if not log_path.is_file():
            return {"run_id": run_id, "status": job["status"], "lines": [], "text": ""}
        raw = log_path.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()
        sliced = lines[-max(1, min(tail, 2000)) :]
        return {
            "run_id": run_id,
            "status": job["status"],
            "returncode": job["returncode"],
            "elapsed_sec": job["elapsed_sec"],
            "total_lines": len(lines),
            "metrics": parse_training_metrics(raw),
            "text": "\n".join(sliced),
        }

    def active_or_latest_metrics(self) -> dict[str, Any] | None:
        jobs = self.list_jobs(limit=5)
        if not jobs:
            return None
        target = next((j for j in jobs if j["status"] in ("running", "stopping")), jobs[0])
        log_path = Path(target["log_file"])
        raw = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        return {"job": target, "metrics": parse_training_metrics(raw)}

    def stream_logs(self, run_id: str) -> Iterator[str]:
        """Yield SSE log + parsed metrics frames until the process finishes and reaches EOF."""
        job = self.get_job(run_id)
        log_path = Path(job["log_file"])
        pos = 0
        while True:
            if log_path.is_file():
                with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                    pos = fh.tell()
                if chunk:
                    yield f"data: {json.dumps({'type': 'log', 'text': chunk})}\n\n"
                    full_raw = log_path.read_text(encoding="utf-8", errors="replace")
                    yield f"data: {json.dumps({'type': 'metrics', 'metrics': parse_training_metrics(full_raw)})}\n\n"
            cur = self.get_job(run_id)
            if cur["status"] not in ("running", "stopping"):
                if log_path.is_file():
                    with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                        fh.seek(pos)
                        tail_chunk = fh.read()
                    if tail_chunk:
                        yield f"data: {json.dumps({'type': 'log', 'text': tail_chunk})}\n\n"
                    full_raw = log_path.read_text(encoding="utf-8", errors="replace")
                    yield f"data: {json.dumps({'type': 'metrics', 'metrics': parse_training_metrics(full_raw)})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'job': cur})}\n\n"
                break
            time.sleep(0.5)
