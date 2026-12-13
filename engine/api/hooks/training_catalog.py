"""Training job catalog, pinned launch constants, and live log metrics parsing."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[3]
API_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LOGS_DIR = Path(os.environ.get("SYMON_TRAINING_LOGS_DIR", str(API_DATA_DIR / "training_logs")))
TRAINING_ROOT = Path(os.environ.get("SYMON_TRAINING_ROOT", str(STACK_ROOT / "training")))

# Pinned commercial-readiness 7h SFT launch constants
BASE_CKPT_REL = "symon-322m-instruct/pretrain/checkpoints/best.pt"
BASE_CKPT_SHA256 = "aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a"
DATA_DIR_REL = "symon-322m-instruct/sft/data/commercial-7h"
FROZEN_SPLIT_REL = f"{DATA_DIR_REL}/frozen/sft_chat.json"
FROZEN_SPLIT_DIGEST_REL = f"{DATA_DIR_REL}/frozen/sft_chat.sha256"
MANIFEST_REL = f"{DATA_DIR_REL}/frozen/MANIFEST.json"
MANIFEST_DIGEST_REL = f"{DATA_DIR_REL}/frozen/MANIFEST.sha256"
SOURCES_DIR_REL = f"{DATA_DIR_REL}/sources"
HELDOUT_FRESH_REL = "symon-322m-instruct/sft/data/repro-36k/held_out_fresh.json"
RUNS_ROOT_REL = "symon-322m-instruct/sft/runs/commercial-7h"

TARGET_RUN_HOURS = 7.0
TARGET_RUN_SECONDS = int(TARGET_RUN_HOURS * 3600)
SAFE_STOP_MARGIN_SEC = 300
STEPS_PER_SEC_ESTIMATE = 0.25
MAX_STEPS_HARD_CAP = int((TARGET_RUN_SECONDS - SAFE_STOP_MARGIN_SEC) * STEPS_PER_SEC_ESTIMATE)
MICRO_BATCH = 4
GRAD_ACCUM = 8
MAX_ITEM_EPOCH_EXPOSURE = 3.0
MAX_ASST_TOKEN_EPOCH_EXPOSURE = 3.0

SCRIPT_2DAY_REL = "symon-322m-instruct/sft/run_2day_pipeline.sh"
PRETRAIN_CKPT_DIR_REL = "symon-322m-instruct/pretrain/checkpoints"
PIPELINE_2DAY_EXPORT_OUT_REL = "symon-322m-instruct/deploy/exports/sft_chat_322m_hf"

_STEP_RE = re.compile(
    r"step\s+(\d+)/(\d+)\s*\|\s*loss\s+([0-9.]+)\s*\|\s*lr\s+([0-9.eE+-]+)\s*\|\s*"
    r"gnorm\s+([0-9.]+)\s*\|\s*([0-9,]+)\s*tok/s\s*\|\s*VRAM\s+([0-9.]+)/([0-9.]+)\s*GB\s*\|\s*ETA\s+([0-9.]+m)"
)
_LADDER_STEP_RE = re.compile(
    r"step\s+(\d+)/(\d+)\s*\|\s*loss\s+([0-9.]+)\s*\|\s*(?:lr\s+([0-9.eE+-]+)\s*\|\s*)?"
    r"reward\s+([+-]?[0-9.]+)\s*\|\s*gnorm\s+([0-9.]+)\s*\|\s*(?:([0-9,]+)\s*tok/s\s*\|\s*)?"
    r"VRAM\s+([0-9.]+)(?:/([0-9.]+))?\s*GB\s*\|\s*([0-9.]+)s/step(?:\s*\|\s*(.+))?"
)
_LADDER_BANNER_RE = re.compile(r"SYMON-CODER LADDER\s*\|\s*(.+)")
_EVAL_RE = re.compile(
    r"\[EVAL\s+step\s+(\d+)\]\s*val_loss\s+([0-9.]+)\s*\(ppl\s+([0-9.]+)\)\s*\|\s*tokens_seen\s+([0-9.]+)M"
)
_SAMPLE_RE = re.compile(r"\[SAMPLE\]\s*(.+)")
_STAGE_RE = re.compile(r"\[(STAGE\s+\d+/\d+)\]\s*(.+)")


def _resolve_python() -> str:
    for cand in (
        STACK_ROOT / ".venv/bin/python",
        TRAINING_ROOT / ".venv/bin/python",
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return "python3"


def _format_eta(seconds: float) -> str:
    sec = max(0.0, float(seconds))
    if sec >= 3600.0:
        return f"{sec / 3600.0:.1f}h"
    return f"{sec / 60.0:.1f}m"


def sha256_of_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_training_metrics(log_text: str) -> dict[str, Any]:
    """Extract structured live step counters, loss curve, evals, and sample responses from training output."""
    metrics: dict[str, Any] = {
        "stage": None,
        "step": None,
        "max_steps": None,
        "progress_pct": 0.0,
        "loss": None,
        "reward": None,
        "lr": None,
        "gnorm": None,
        "tok_per_sec": None,
        "sec_per_step": None,
        "vram_peak_gb": None,
        "vram_reserved_gb": None,
        "eta": None,
        "val_loss": None,
        "ppl": None,
        "tokens_seen_m": None,
        "loss_history": [],
        "eval_history": [],
        "samples": [],
        "adaptive": None,
    }
    cur_step = 0
    for line in log_text.splitlines():
        m_stage = _STAGE_RE.search(line)
        if m_stage:
            metrics["stage"] = f"{m_stage.group(1)}: {m_stage.group(2).strip()}"
            continue
        m_ban = _LADDER_BANNER_RE.search(line)
        if m_ban:
            metrics["stage"] = m_ban.group(1).strip()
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
        m_ladder = _LADDER_STEP_RE.search(line)
        if m_ladder:
            s = int(m_ladder.group(1))
            ms = int(m_ladder.group(2))
            loss = float(m_ladder.group(3))
            sec_per_step = float(m_ladder.group(10))
            cur_step = s
            metrics["step"] = s
            metrics["max_steps"] = ms
            metrics["progress_pct"] = round((s / max(1, ms)) * 100.0, 1)
            metrics["loss"] = loss
            if m_ladder.group(4):
                metrics["lr"] = m_ladder.group(4)
            metrics["reward"] = float(m_ladder.group(5))
            metrics["gnorm"] = float(m_ladder.group(6))
            if m_ladder.group(7):
                metrics["tok_per_sec"] = int(m_ladder.group(7).replace(",", ""))
            metrics["vram_peak_gb"] = float(m_ladder.group(8))
            if m_ladder.group(9):
                metrics["vram_reserved_gb"] = float(m_ladder.group(9))
            metrics["sec_per_step"] = sec_per_step
            metrics["eta"] = _format_eta(max(0, ms - s) * sec_per_step)
            if m_ladder.group(11):
                metrics["adaptive"] = m_ladder.group(11).strip()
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


def _build_job_catalog() -> list[dict[str, Any]]:
    py = _resolve_python()
    return [
        # --- Symon 27B (Qwen3.8-27B Apache-2.0 Commercial Pipeline) ---
        {
            "id": "symon27b_qlora_sft",
            "name": "Symon 27B · QLoRA NF4 SFT + BF16 Merge",
            "model_id": "symon-27b",
            "stage": "sft",
            "stage_label": "Symon 27B Fine-Tuning",
            "category": "sft",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~25-35 min",
            "description": "Trains 4-bit NF4 QLoRA adapters (r=16, alpha=32) over Apache-2.0 Qwen/Qwen3.8-27B and merges into BF16 weights.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "symon-27b/finetune_symon27b.py")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "symon27b_commercial_bench",
            "name": "Symon 27B · Commercial Benchmark & IQ4_XS Gate",
            "model_id": "symon-27b",
            "stage": "verify",
            "stage_label": "Symon 27B Commissioning",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~4 min",
            "description": "Runs 12-task Arena coding/systems suite + Stripe HMAC webhook + Reasoning On/Off & identity verification.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "symon-27b/benchmark_symon27b.py")],
            "cwd": str(TRAINING_ROOT),
        },
        # --- Quick Checks & Exports ---
        {
            "id": "test_sanity",
            "name": "CUDA Sanity Suite (6 Tests)",
            "model_id": "symon-322m-instruct",
            "stage": "verify",
            "stage_label": "Verification & Preflight",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~10s",
            "description": "Verifies tied weights, KV-cache parity, compile+AdamW resume, uint16 shards, best.pt load, and --init-from + RNG reproducibility.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "engines/transformer_torch/test_sanity.py")],
            "cwd": str(TRAINING_ROOT / "engines/transformer_torch"),
        },
        {
            "id": "test_all",
            "name": "Full Training Test Suite (11/11)",
            "model_id": "symon-322m-instruct",
            "stage": "verify",
            "stage_label": "Verification & Preflight",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~20s",
            "description": "Runs all standalone model-layout, CUDA, interaction, Symon export, and PDF verification tests.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "test_all.py")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "preflight_mb9",
            "name": "RTX 5070 Ti VRAM Preflight (mb=9)",
            "model_id": "symon-322m-instruct",
            "stage": "verify",
            "stage_label": "Verification & Preflight",
            "category": "verify",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~25s",
            "description": "3-step compiled BF16 dry-run measuring exact peak VRAM and BPE tok/s before long training.",
            "cmd": [py, "-u", str(TRAINING_ROOT / "engines/transformer_torch/transformer_322m.py"), "--micro-batch", "9", "--no-ckpt", "--compile"],
            "cwd": str(TRAINING_ROOT / "engines/transformer_torch"),
        },
        {
            "id": "export_hf",
            "name": "Export best.pt → Symon SafeTensors",
            "model_id": "symon-322m-instruct",
            "stage": "export",
            "stage_label": "Deploy & Export",
            "category": "export",
            "uses_gpu": False,
            "long_run": False,
            "est_time": "~15s",
            "description": "Maps symon-322m-instruct/pretrain/checkpoints/best.pt to SymonForCausalLM SafeTensors + offline GPT-2 vocab.json & merges.txt.",
            "cmd": [
                py, "-u", str(TRAINING_ROOT / "engines/transformer_torch/export_hf_and_gguf.py"),
                "--checkpoint", str(TRAINING_ROOT / "symon-322m-instruct/pretrain/checkpoints/best.pt"),
                "--out-dir", str(TRAINING_ROOT / "symon-322m-instruct/deploy/exports/fineweb_322m_hf"),
            ],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "build_pdfs",
            "name": "Rebuild Illustrated PDF Guides",
            "model_id": "symon-322m-instruct",
            "stage": "export",
            "stage_label": "Deploy & Export",
            "category": "export",
            "uses_gpu": False,
            "long_run": False,
            "est_time": "~4s",
            "description": "Rebuilds Transformer_Visual_Reference_Guide.pdf and LLM_Roadmap_Guide.pdf in training/docs/.",
            "cmd": ["bash", "-lc", f'"{py}" docs/build_visual_guide_pdf.py && "{py}" docs/build_roadmap_pdf.py'],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "sync_verify",
            "name": "MinIO S3 Byte Verify",
            "model_id": "symon-322m-instruct",
            "stage": "storage",
            "stage_label": "MinIO Object Storage",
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
            "model_id": "symon-322m-instruct",
            "stage": "storage",
            "stage_label": "MinIO Object Storage",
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
            "model_id": "symon-322m-instruct",
            "stage": "sft",
            "stage_label": "Chat SFT & Pipelines",
            "category": "train_short",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~4 min",
            "description": "Quick assistant-masked Chat SFT test on 2,000 dialogues with live chat responses every 25 steps.",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/sft/run_smoke.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_tiny_shakespeare",
            "name": "Train TinyShakespeare (10.75M)",
            "model_id": "symon-322m-instruct",
            "stage": "labs",
            "stage_label": "Labs & Foundations",
            "category": "train_short",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~30s",
            "description": "Trains the standalone 10.75M char-level Transformer in symon-322m-instruct/labs/tiny_shakespeare/.",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/labs/tiny_shakespeare/train.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_tinystories_smoke",
            "name": "TinyStories 322M Smoke (100 steps)",
            "model_id": "symon-322m-instruct",
            "stage": "labs",
            "stage_label": "Labs & Foundations",
            "category": "train_short",
            "uses_gpu": True,
            "long_run": False,
            "est_time": "~5 min",
            "description": "Runs the 100-step TinyStories 322M smoke preset (run_smoke.sh).",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/labs/tinystories/run_smoke.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        # --- Long Multi-Hour Training Runs (require explicit confirmation) ---
        {
            "id": "pipeline_2day_pro",
            "name": "2-Day Full Pipeline (FineWeb 17k→36k + Chat SFT + GGUF)",
            "model_id": "symon-322m-instruct",
            "stage": "sft",
            "stage_label": "Chat SFT & Pipelines",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~28-36 hr",
            "description": "Recommended 2-day away run (AMD headless mode): finishes 17k→18k cooldown, extends pretraining to 36k (~4.6B tok), runs 4,000-step Chat SFT, and auto-exports HF + GGUF.",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/sft/run_2day_pipeline.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "pipeline_overnight_chat",
            "name": "Overnight Chat Pipeline (FineWeb 17k→18k + Chat SFT + GGUF)",
            "model_id": "symon-322m-instruct",
            "stage": "sft",
            "stage_label": "Chat SFT & Pipelines",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~5-6 hr",
            "description": "Finishes FineWeb 17k→18k cooldown (~1.1 hr), runs 3,000-step Chat SFT (~4 hr), and exports HF + GGUF.",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/sft/run_overnight_chat.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "sft_chat_full",
            "name": "Full Chat Instruction SFT Only (3,000 steps)",
            "model_id": "symon-322m-instruct",
            "stage": "sft",
            "stage_label": "Chat SFT & Pipelines",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~3.5 hr",
            "description": "Trains assistant-masked conversational Chat SFT on 60k smoltalk+ultrachat+alpaca dialogues.",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/sft/run_sft_full.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "sft_chat_7h_from_36k",
            "name": "Train Symon Chat (7-hour SFT budget from 36k base)",
            "model_id": "symon-322m-instruct",
            "stage": "sft",
            "stage_label": "Chat SFT & Pipelines",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~7 hr (wall-clock)",
            "description": (
                "Commercial-readiness Chat SFT candidate. Wall-clock budget: 7 hours including evals "
                "and checkpoint saves (actual wall-clock typically shorter at the 3-epoch cap the "
                "manifest records). Initialized from training/symon-322m-instruct/pretrain/"
                "checkpoints/best.pt (pinned 36k, SHA aa7df6d5...). Dataset: frozen split of "
                "OpenAssistant/oasst2 (Apache-2.0) + CohereLabs/aya_dataset English/original "
                "(Apache-2.0) at the pinned HuggingFace revisions recorded in MANIFEST.json. "
                "Uses the existing train_sft.py runner through repro_sft.py's verified "
                "frozen-split loader. A fresh run directory is created under runs/commercial-7h/ "
                "each launch; preserves resumable checkpoints."
            ),
            "cmd": [
                py,
                "-u",
                str(TRAINING_ROOT / "symon-322m-instruct/sft/repro_sft.py"),
                "run",
                str(TRAINING_ROOT / FROZEN_SPLIT_REL),
                "__FROZEN_SPLIT_DIGEST__",
                str(TRAINING_ROOT / BASE_CKPT_REL),
                "__SFT_RUN_OUT_DIR__",
                "--max-steps",
                "__MAX_STEPS_FROM_MANIFEST__",
            ],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_tinystories_2k",
            "name": "TinyStories 322M Resume (2,000 steps)",
            "model_id": "symon-322m-instruct",
            "stage": "labs",
            "stage_label": "Labs & Foundations",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~2.4 hr",
            "description": "Resumes TinyStories 322M to 2,000 steps (~262M BPE tokens).",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/labs/tinystories/run_2k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_fineweb_15k",
            "name": "FineWeb-Edu 322M Max Speed (mb=9 · 15.3 GiB)",
            "model_id": "symon-322m-instruct",
            "stage": "pretrain",
            "stage_label": "Pretrain (FineWeb-Edu 322M)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~1 hr (17k→18k)",
            "description": "Resumes FineWeb-Edu 322M final WSD cooldown (requires headless GPU mode & unloaded inference model).",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/pretrain/run_15k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_fineweb_10k",
            "name": "FineWeb-Edu 322M Dual-Monitor (mb=4 · 9.8 GiB)",
            "model_id": "symon-322m-instruct",
            "stage": "pretrain",
            "stage_label": "Pretrain (FineWeb-Edu 322M)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~1.2 hr",
            "description": "Desktop-safe FineWeb-Edu 322M preset (~27.7k tok/s, fits alongside desktop display).",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/pretrain/run_10k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
        {
            "id": "train_fineweb_8k",
            "name": "FineWeb-Edu 322M Low-VRAM (--grad-ckpt · 8.0 GiB)",
            "model_id": "symon-322m-instruct",
            "stage": "pretrain",
            "stage_label": "Pretrain (FineWeb-Edu 322M)",
            "category": "train_long",
            "uses_gpu": True,
            "long_run": True,
            "est_time": "~1.4 hr",
            "description": "Lowest-VRAM FineWeb-Edu 322M preset with activation checkpointing (~24.4k tok/s).",
            "cmd": ["bash", str(TRAINING_ROOT / "symon-322m-instruct/pretrain/run_8k.sh")],
            "cwd": str(TRAINING_ROOT),
        },
    ]


def public_catalog() -> list[dict[str, Any]]:
    return [{k: v for k, v in item.items() if k not in ("cmd", "cwd")} for item in _build_job_catalog()]


def find_catalog_spec(job_id: str) -> dict[str, Any]:
    for item in _build_job_catalog():
        if item["id"] == job_id:
            return item
    raise KeyError(f"Unknown training job_id: {job_id}")
