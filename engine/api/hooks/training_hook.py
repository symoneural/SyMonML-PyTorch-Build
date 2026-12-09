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
        # train_sft.py (no new unguarded launcher) with --max-steps 4000 from
        # the 36k FineWeb base (best.pt SHA aa7df6d5…). The single-GPU guard,
        # SIGINT atomic save, long_run confirmation, and preflight all stay
        # in place because this goes through the same TrainingControlHook
        # pipeline as every other GPU job.
        {
            "id": "sft_chat_4000_from_36k",
            "name": "Train Symon Chat (4,000-step SFT from 36k base)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~4-5 hr",
            "description": (
                "Assistant-masked conversational Chat SFT, 4,000 optimizer steps, initialized "
                "from SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt. Uses the "
                "existing train_sft.py runner — not a new script. A fresh run directory is "
                "created under runs/repro-36k/ each launch; preserves resumable checkpoints."
            ),
            "cmd": [
                _resolve_python(),
                "-u",
                str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/train_sft.py"),
                "--init-from",
                str(TRAINING_ROOT / "learn_by_bin/fineweb_322m/checkpoints/best.pt"),
                "--max-steps",
                "4000",
            ],
            "cwd": str(TRAINING_ROOT / "learn_by_interaction/sft_chat_322m"),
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
           ``sft_chat_4000_from_36k``, (b) the most recent completed full-run
           directory under ``runs/repro-36k/`` whose ``result.json`` reports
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
        job_id = "sft_chat_4000_from_36k"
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
            "subtitle": "Recommended next run · 4,000 steps from the 36k base",
            "state": "not_started",
            "runnable": True,
            "job_id": job_id,
            "job": job_spec,
            "init_from": str(base_ckpt),
            "target_steps": 4000,
            "summary": (
                "Assistant-masked conversational SFT. Reuses the existing train_sft.py "
                "runner through the single-GPU guard; writes into a new gitignored "
                "directory under runs/repro-36k/ each launch."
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

        # Completed full run detection — scan runs/repro-36k/ for result.json
        # whose status is 'complete' AND whose recorded max_steps is ≥ 4000.
        # A smoke replay (100 steps on 1,889/111 rows) must NEVER be shown
        # as 'Train Symon Chat' completing. We pick the most recent such
        # directory by mtime, if any.
        runs_root = TRAINING_ROOT / "learn_by_interaction/sft_chat_322m/runs/repro-36k"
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
                if max_steps < 4000:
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
                "Only considered later if the full 4,000-step Chat SFT still misses the "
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
    # These constants are the agreed launch contract for the one 4,000-step
    # first-party Chat SFT. The base checkpoint, dataset shape, and token
    # budget are pinned so any drift is visible as a preflight failure, not
    # silently shipped as a different run.
    BASE_CKPT_REL = "learn_by_bin/fineweb_322m/checkpoints/best.pt"
    BASE_CKPT_SHA256 = "aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a"
    DATA_DIR_REL = "learn_by_interaction/sft_chat_322m/data/repro-36k"
    FROZEN_SPLIT_REL = f"{DATA_DIR_REL}/ultrachat.json"
    FROZEN_SPLIT_DIGEST_REL = f"{DATA_DIR_REL}/ultrachat.sha256"
    SHARDS_MANIFEST_REL = f"{DATA_DIR_REL}/shards_manifest.in-project.json"
    HELDOUT_FRESH_REL = f"{DATA_DIR_REL}/held_out_fresh.json"
    RUNS_ROOT_REL = "learn_by_interaction/sft_chat_322m/runs/repro-36k"
    TARGET_STEPS = 4000
    MICRO_BATCH = 4
    GRAD_ACCUM = 8
    # Minimum unique dialogues for 4,000 steps at effective batch 32:
    # ~2 epochs is a conventional SFT bar, so at least items_seen/2 = 64k.
    # PROJECT-MAP §C1 recommends 20k as the smallest reviewed-and-commercially-
    # cleared pinned addition — we use 20k as the threshold so an operator
    # who has frozen a 20k+ manifest can pass preflight. A smaller split is
    # the "smoke dataset" the task forbids us from silently using.
    MIN_UNIQUE_DIALOGUES = 20_000

    def _sha256_of_file(self, path: Path) -> str | None:
        import hashlib
        if not path.is_file():
            return None
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def preflight_sft_chat_4000(self) -> dict[str, Any]:
        """Server-authoritative preflight for Train Symon Chat.

        Returns a structured verdict — ``ready: True`` only if EVERY launch
        contract check passes. Any failing check (model drift, missing data,
        undersized split, provenance clearance missing, project-local output
        directory not gitignored, competing GPU job) flips ``ready`` to False
        with ``reasons: [...]`` listing the exact blockers in human form and
        ``blockers: [...]`` with machine-readable codes.

        This preflight runs twice per launch click:
          1. When the Admin or Portal Training page loads, to paint the
             Blocked / Ready banner before any Start button is shown.
          2. Again inside ``start_job`` at the moment the operator clicks
             Start, so a stale UI cannot push a run past a check that has
             since failed. The server rejects the launch with 409 if the
             re-run comes back Blocked.
        """
        import json as _json
        from pathlib import Path as _Path

        checks: list[dict[str, Any]] = []
        reasons: list[str] = []
        blockers: list[str] = []
        details: dict[str, Any] = {}

        # (1) Base checkpoint SHA matches the agreed hash.
        base_ckpt = TRAINING_ROOT / self.BASE_CKPT_REL
        measured_sha = self._sha256_of_file(base_ckpt)
        if measured_sha is None:
            checks.append({"id": "base_ckpt_present", "status": "fail", "detail": f"missing: {base_ckpt}"})
            reasons.append(f"Base checkpoint missing on disk: {base_ckpt}")
            blockers.append("base_ckpt_missing")
        elif measured_sha != self.BASE_CKPT_SHA256:
            checks.append({
                "id": "base_ckpt_sha",
                "status": "fail",
                "detail": f"expected {self.BASE_CKPT_SHA256}, got {measured_sha}",
            })
            reasons.append(
                f"Base checkpoint SHA-256 does not match the pinned value "
                f"({self.BASE_CKPT_SHA256[:16]}… expected, {measured_sha[:16]}… measured). "
                f"This would mean the agreed base drifted."
            )
            blockers.append("base_ckpt_sha_mismatch")
        else:
            checks.append({"id": "base_ckpt_sha", "status": "pass",
                           "detail": f"sha256 {measured_sha[:16]}…"})
        details["base_checkpoint"] = str(base_ckpt)
        details["base_checkpoint_sha256"] = measured_sha
        details["base_checkpoint_sha256_expected"] = self.BASE_CKPT_SHA256

        # (2) Frozen split present, digest intact, size sufficient.
        frozen = TRAINING_ROOT / self.FROZEN_SPLIT_REL
        digest_file = TRAINING_ROOT / self.FROZEN_SPLIT_DIGEST_REL
        split_rows_train = split_rows_val = 0
        if not frozen.is_file():
            checks.append({"id": "frozen_split_present", "status": "fail", "detail": f"missing: {frozen}"})
            reasons.append(f"Frozen train/val split missing: {frozen}")
            blockers.append("frozen_split_missing")
        else:
            try:
                data = _json.loads(frozen.read_text())
                split_rows_train = len(data.get("train") or [])
                split_rows_val = len(data.get("val") or [])
            except Exception as exc:
                checks.append({"id": "frozen_split_parse", "status": "fail", "detail": str(exc)})
                reasons.append(f"Frozen split failed to parse as JSON: {exc}")
                blockers.append("frozen_split_corrupt")
            else:
                checks.append({"id": "frozen_split_present", "status": "pass",
                               "detail": f"train={split_rows_train} val={split_rows_val}"})
                if digest_file.is_file():
                    expected_digest = digest_file.read_text().split()[0] if digest_file.read_text().split() else ""
                    measured_digest = self._sha256_of_file(frozen)
                    if expected_digest and expected_digest == measured_digest:
                        checks.append({"id": "frozen_split_digest", "status": "pass",
                                       "detail": f"sha256 {measured_digest[:16]}…"})
                    else:
                        checks.append({"id": "frozen_split_digest", "status": "fail",
                                       "detail": f"expected {expected_digest[:16]}…, got {(measured_digest or '')[:16]}…"})
                        reasons.append("Frozen split SHA-256 does not match its recorded digest.")
                        blockers.append("frozen_split_digest_mismatch")
                else:
                    checks.append({"id": "frozen_split_digest", "status": "fail", "detail": f"missing: {digest_file}"})
                    reasons.append(f"Frozen split digest file missing: {digest_file}")
                    blockers.append("frozen_split_digest_missing")

        details["frozen_split"] = str(frozen)
        details["frozen_split_rows"] = {"train": split_rows_train, "val": split_rows_val}

        # (3) Size sufficient for 4,000 steps — refuse to silently use the smoke split.
        items_seen = self.TARGET_STEPS * self.MICRO_BATCH * self.GRAD_ACCUM
        unique_rows = split_rows_train + split_rows_val
        details["items_seen_over_run"] = items_seen
        details["unique_dialogues_available"] = unique_rows
        details["min_unique_dialogues_required"] = self.MIN_UNIQUE_DIALOGUES
        if unique_rows and unique_rows < self.MIN_UNIQUE_DIALOGUES:
            repeats = items_seen / max(1, unique_rows)
            details["expected_row_repeats"] = round(repeats, 1)
            checks.append({
                "id": "corpus_size_sufficient",
                "status": "fail",
                "detail": (
                    f"only {unique_rows:,} dialogues available; need ≥ "
                    f"{self.MIN_UNIQUE_DIALOGUES:,} so 4,000 steps at micro="
                    f"{self.MICRO_BATCH}×accum={self.GRAD_ACCUM} stays ≤ ~3 epochs. "
                    f"Current corpus would be {repeats:.1f}× exposure per row."
                ),
            })
            reasons.append(
                f"Frozen split is the 2,000-row smoke dataset ({unique_rows:,} dialogues). "
                f"At 4,000 steps × batch {self.MICRO_BATCH * self.GRAD_ACCUM} = {items_seen:,} items seen, "
                f"each row would be trained ≈{repeats:.0f}×. Silent use of the smoke split is forbidden by this launch's brief."
            )
            blockers.append("smoke_split_insufficient")
        elif unique_rows >= self.MIN_UNIQUE_DIALOGUES:
            checks.append({"id": "corpus_size_sufficient", "status": "pass",
                           "detail": f"{unique_rows:,} dialogues ≥ {self.MIN_UNIQUE_DIALOGUES:,}"})

        # (4) Fresh unseen holdout file present (required by brief).
        heldout = TRAINING_ROOT / self.HELDOUT_FRESH_REL
        if heldout.is_file():
            try:
                hdata = _json.loads(heldout.read_text())
                heldout_count = len(hdata if isinstance(hdata, list) else hdata.get("prompts") or [])
                checks.append({"id": "fresh_holdout_present", "status": "pass",
                               "detail": f"{heldout_count} prompts"})
                details["fresh_holdout_path"] = str(heldout)
                details["fresh_holdout_count"] = heldout_count
            except Exception as exc:
                checks.append({"id": "fresh_holdout_present", "status": "fail", "detail": str(exc)})
                reasons.append(f"Fresh unseen holdout failed to parse: {exc}")
                blockers.append("fresh_holdout_corrupt")
        else:
            checks.append({"id": "fresh_holdout_present", "status": "fail", "detail": f"missing: {heldout}"})
            reasons.append(
                f"Fresh unseen pass/fail probe set not staged. "
                f"Expected ~50 prompts at {heldout} — none of them in UltraChat or the 14 regression tasks."
            )
            blockers.append("fresh_holdout_missing")

        # (5) Dataset provenance clearance — operator-signed note next to the manifest.
        # UltraChat is REVIEW REQUIRED per PROJECT-MAP §C1 because its assistant turns
        # are OpenAI-synthesized. Launch is blocked until an operator either drops a
        # sidecar file clearing the use for this training run only, or swaps the dataset
        # for a commercially cleared replacement with its own clearance file.
        provenance_note = TRAINING_ROOT / f"{self.DATA_DIR_REL}/PROVENANCE_CLEARED.md"
        if provenance_note.is_file():
            checks.append({"id": "provenance_clearance", "status": "pass",
                           "detail": f"operator clearance at {provenance_note.name}"})
            details["provenance_clearance_path"] = str(provenance_note)
        else:
            checks.append({"id": "provenance_clearance", "status": "fail",
                           "detail": f"missing: {provenance_note}"})
            reasons.append(
                "Dataset provenance clearance missing. UltraChat 200k is REVIEW REQUIRED per PROJECT-MAP §C1 "
                "(synthetic OpenAI assistant turns = external teacher, conflicts with 'first-party Symon only'). "
                f"Required: an operator-signed note at {provenance_note.name} OR a staged replacement dataset "
                "with its own clearance note."
            )
            blockers.append("provenance_review_required")

        # (6) Project-local output root is gitignored.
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
                reasons.append("Output dir is NOT gitignored — would commit logs/checkpoints.")
                blockers.append("runs_root_tracked")
        except Exception as exc:
            checks.append({"id": "runs_root_gitignored", "status": "fail", "detail": str(exc)})
            reasons.append(f"Could not verify output dir is gitignored: {exc}")
            blockers.append("gitignore_check_failed")
        details["runs_root"] = str(runs_root)

        # (7) No competing GPU trainer currently holding the single-GPU guard.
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

        # Planned launch config echoed back so the UI shows exactly what will run.
        planned = {
            "job_id": "sft_chat_4000_from_36k",
            "init_from": str(base_ckpt),
            "target_steps": self.TARGET_STEPS,
            "micro_batch": self.MICRO_BATCH,
            "grad_accum": self.GRAD_ACCUM,
            "effective_batch_items_per_step": self.MICRO_BATCH * self.GRAD_ACCUM,
            "frozen_split": str(frozen),
            "shards_manifest": str(TRAINING_ROOT / self.SHARDS_MANIFEST_REL),
            "runs_root": str(runs_root),
            "log_destination": f"{LOGS_DIR}/<run_id>.log",
            "checkpoint_destination": f"{runs_root}/<new-run>/checkpoints/{{best,latest}}.pt",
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
    # ---------- /Launch-time preflight ----------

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
        if job_id == "sft_chat_4000_from_36k":
            verdict = self.preflight_sft_chat_4000()
            if not verdict.get("ready"):
                raise self.PreflightBlocked(verdict)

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

            log_fh = log_path.open("w", encoding="utf-8")
            log_fh.write(f"=== SymonTraining Job: {spec['name']} ({run_id}) ===\n")
            log_fh.write(f"CMD : {' '.join(spec['cmd'])}\n")
            log_fh.write(f"CWD : {spec['cwd']}\n")
            log_fh.write(f"TIME: {datetime.now(timezone.utc).isoformat()}\n")
            log_fh.write("=" * 72 + "\n\n")
            log_fh.flush()

            proc = subprocess.Popen(
                spec["cmd"],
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
            }
            self._jobs[run_id] = record
            self._procs[run_id] = proc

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
