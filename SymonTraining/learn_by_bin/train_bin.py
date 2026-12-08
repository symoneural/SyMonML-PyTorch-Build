"""
Step 2C: Full-Scale Trainer for Your Modern ~322M Transformer (RTX 5070 Ti)
===========================================================================
Features:
  - Zero-RAM-spike data loading via numpy.memmap over uint16 train.bin / val.bin
  - BF16 mixed precision + per-block torch.compile (Triton) + fused AdamW
  - Gradient accumulation (default 8 x 16 x 1024 = 131,072 BPE tokens per update!)
  - WSD (Warmup -> Stable -> Decay) learning-rate schedule
  - Full resumable checkpoints (latest.pt with optimizer state + Ctrl+C safe save)
  - Lightweight BF16 best-validation checkpoint (best.pt, ~615 MB) for Step 2D sample.py
  - Live TensorBoard curves + periodic KV-cached story generation right in the terminal
  - Automatic <15 GB VRAM safety guard on step 1

Quick 5-minute smoke test (~100 steps = 13.1M BPE tokens):
  python step2/train.py --max-steps 100 --eval-every 25 --save-every 50

Watch live TensorBoard curves (optional, in a second terminal):
  tensorboard --logdir step2/runs

Resume seamlessly into a longer run (e.g. 2,000 steps = 262M BPE tokens, ~2.4 hours):
  python step2/train.py --resume --max-steps 2000 --eval-every 100 --save-every 250
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import socket
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np
import tiktoken
import torch
import torch.nn.functional as F
from torch.utils.tensorboard import SummaryWriter

import sys
from pathlib import Path as _Path

_REPO_ROOT = str(_Path(__file__).resolve().parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from config_322m import ModelConfig, TrainConfig
from transformer_322m import ModernTransformerLM


# =============================================================================
# DATA LOADING (SSD uint16 .bin -> pinned RAM -> GPU VRAM)
# =============================================================================
def open_memmap(path: Path) -> np.memmap:
    """Memory-map a uint16 .bin shard directly from SSD (near-zero System RAM usage)."""
    if not path.exists():
        raise FileNotFoundError(
            f"Missing binary shard: {path}\n"
            f"Run data prep first: python prepare/common/prepare_data.py --dataset tinystories"
        )
    return np.memmap(path, dtype=np.uint16, mode="r")


def get_batch(
    mm: np.memmap, batch_size: int, context_len: int, device: torch.device
) -> tuple[torch.Tensor, torch.Tensor]:
    """Sample random (x, y) next-token windows from a memmapped .bin file and copy to VRAM."""
    starts = np.random.randint(0, len(mm) - context_len - 1, size=(batch_size,))
    x_np = np.stack([mm[i : i + context_len] for i in starts]).astype(np.int64)
    y_np = np.stack([mm[i + 1 : i + context_len + 1] for i in starts]).astype(np.int64)
    x = torch.from_numpy(x_np)
    y = torch.from_numpy(y_np)
    if device.type == "cuda":
        if device.type == "cuda":
            x = x.pin_memory().to(device, non_blocking=True)
            y = y.pin_memory().to(device, non_blocking=True)
        else:
            x = x.to(device)
            y = y.to(device)
    else:
        x, y = x.to(device), y.to(device)
    return x, y


# =============================================================================
# WSD LEARNING RATE SCHEDULE (Warmup -> Stable -> Cosine Decay)
# =============================================================================
def get_wsd_lr(step: int, max_steps: int, warmup_steps: int, decay_steps: int, max_lr: float, min_lr: float) -> float:
    """
    Warmup-Stable-Decay schedule:
      - Warmup : linear ramp 0 -> max_lr
      - Stable : flat peak learning rate (lets you extend training cleanly with --resume!)
      - Decay  : smooth cosine cooldown max_lr -> min_lr over the final decay_steps
    """
    # Clamp warmup/decay automatically for short smoke tests
    warmup = min(warmup_steps, max(1, max_steps // 10))
    decay = min(decay_steps, max(1, max_steps // 5))
    decay_start = max(warmup, max_steps - decay)

    if step <= warmup:
        return max_lr * (step / warmup)
    if step <= decay_start:
        return max_lr
    progress = (step - decay_start) / max(1, max_steps - decay_start)
    return min_lr + 0.5 * (max_lr - min_lr) * (1.0 + math.cos(math.pi * progress))


# =============================================================================
# EVALUATION & LIVE STORY PREVIEW
# =============================================================================
@torch.no_grad()
def evaluate_val_loss(
    model: ModernTransformerLM,
    val_mm: np.memmap,
    mcfg: ModelConfig,
    tcfg: TrainConfig,
    device: torch.device,
) -> float:
    """Measure average cross-entropy loss on held-out val.bin without storing gradients."""
    model.eval()
    losses = []
    for _ in range(tcfg.eval_iters):
        xb, yb = get_batch(val_mm, tcfg.micro_batch_size, mcfg.context_len, device)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            _, loss, _ = model(xb, yb, ce_chunk_size=tcfg.ce_chunk_size)
        losses.append(loss.item())
    model.train()
    return sum(losses) / len(losses)


@torch.no_grad()
def generate_preview(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    prompt: str,
    device: torch.device,
    max_new_tokens: int = 64,
    temperature: float = 0.8,
    top_k: int = 50,
) -> str:
    """Fast KV-cached preview generation during training (zero Triton recompiles)."""
    model.eval()
    ids = enc.encode_ordinary(prompt)
    idx = torch.tensor([ids], dtype=torch.long, device=device)

    # 1. Prefill prompt -> initializes KV-cache across all 24 layers
    kv_caches = [None] * model.cfg.n_layers
    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
        logits, _, kv_caches = model(idx, targets=None, kv_caches=kv_caches, start_pos=0)

    generated = list(ids)
    cur_pos = len(ids)

    # 2. Decode one token at a time using cached K/V
    for _ in range(max_new_tokens):
        if cur_pos >= model.cfg.context_len:
            break
        next_logits = logits[:, -1, :] / max(temperature, 1e-5)
        # Never sample padding token IDs above GPT-2's 50,257 real vocab
        next_logits[:, enc.n_vocab :] = float("-inf")
        if top_k > 0:
            v, _ = torch.topk(next_logits, min(top_k, next_logits.size(-1)))
            next_logits[next_logits < v[:, [-1]]] = float("-inf")
        probs = F.softmax(next_logits, dim=-1)
        next_token = torch.multinomial(probs, num_samples=1)
        tok_id = int(next_token.item())
        if tok_id == enc.eot_token:
            break
        generated.append(tok_id)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            logits, _, kv_caches = model(
                next_token, targets=None, kv_caches=kv_caches, start_pos=cur_pos
            )
        cur_pos += 1

    model.train()
    return enc.decode(generated)


# =============================================================================
# CHECKPOINTING (Resumable latest.pt + Lightweight BF16 best.pt)
# =============================================================================
def collect_env_metadata(mcfg: ModelConfig, tcfg: TrainConfig) -> dict:
    """Capture exact hardware, driver, library, and training config metadata for reproducibility."""
    try:
        import triton
        triton_ver = getattr(triton, "__version__", "unknown")
    except Exception:
        triton_ver = None

    try:
        driver_ver = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
            text=True,
            timeout=5,
        ).strip().splitlines()[0]
    except Exception:
        driver_ver = None

    props = torch.cuda.get_device_properties(0) if torch.cuda.is_available() else None
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "hostname": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "python_version": platform.python_version(),
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "cudnn_version": torch.backends.cudnn.version(),
        "triton_version": triton_ver,
        "driver_version": driver_ver,
        "gpu_name": props.name if props else None,
        "gpu_vram_gb": round(props.total_memory / (1024 ** 3), 2) if props else None,
        "precision": "bfloat16",
        "model_config": mcfg.to_dict(),
        "train_config": tcfg.__dict__,
    }


def capture_rng_state() -> dict:
    """Capture Python/NumPy/PyTorch/CUDA RNG states for exact resume reproducibility."""
    state: dict = {
        "torch": torch.get_rng_state(),
        "numpy": np.random.get_state(),
    }
    if torch.cuda.is_available():
        state["torch_cuda"] = torch.cuda.get_rng_state()
    return state


def restore_rng_state(state: dict | None) -> bool:
    """Restore saved RNG states if present in a checkpoint. Returns True when restored."""
    if not isinstance(state, dict):
        return False
    restored = False
    if "torch" in state:
        torch.set_rng_state(state["torch"])
        restored = True
    if "numpy" in state:
        np.random.set_state(state["numpy"])
        restored = True
    if "torch_cuda" in state and torch.cuda.is_available():
        torch.cuda.set_rng_state(state["torch_cuda"])
        restored = True
    return restored


def load_weights_only(
    ckpt_path: Path,
    *,
    context_len: int | None = None,
    rope_theta: float | None = None,
    grad_ckpt: bool = False,
) -> tuple[ModelConfig, dict[str, torch.Tensor], dict]:
    """
    Load ONLY model weights from a checkpoint (for --init-from mid-training / SFT)
    with optional context_len / rope_theta overrides and stripped _orig_mod keys.
    """
    if not ckpt_path.is_file():
        raise FileNotFoundError(f"Init checkpoint not found: {ckpt_path}")
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    if "model_config" not in ckpt or "model_state_dict" not in ckpt:
        raise ValueError(f"Invalid checkpoint (missing model_config/model_state_dict): {ckpt_path}")
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    if context_len is not None:
        mcfg.context_len = int(context_len)
    if rope_theta is not None:
        mcfg.rope_theta = float(rope_theta)
    mcfg.use_grad_checkpoint = grad_ckpt
    clean_sd = {k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()}
    return mcfg, clean_sd, ckpt


def load_resume_checkpoint(latest_path: Path) -> tuple[dict, Path]:
    """Load a resumable checkpoint, preferring latest.pt and falling back to
    latest.pt.prev. Raises RuntimeError if neither file exists OR if neither
    is loadable — --resume MUST NOT silently start fresh (that's what
    omitting --resume is for). See train_bin tests for coverage.
    """
    prev_path = latest_path.with_suffix(".pt.prev")
    last_err: str | None = None
    for candidate in (latest_path, prev_path):
        if not candidate.exists():
            continue
        try:
            ckpt = torch.load(candidate, map_location="cpu", weights_only=False)
            return ckpt, candidate
        except Exception as exc:  # noqa: BLE001 — any torch.load error is a load failure
            last_err = f"{candidate}: {exc}"
            print(f"  WARN: torch.load({candidate}) failed ({exc})")
    if last_err:
        raise RuntimeError(
            f"--resume: no valid checkpoint found; tried {latest_path} and {prev_path}; "
            f"last error: {last_err}"
        )
    raise RuntimeError(
        f"--resume: no checkpoint found at {latest_path} or {prev_path}. "
        f"Omit --resume to start a fresh run, or populate one of these files first."
    )


REQUIRED_CKPT_KEYS = (
    "model_state_dict",
    "optimizer_state_dict",
    "rng_state",
    "model_config",
    "train_config",
    "step",
    "best_val_loss",
    "tokens_seen",
)


def save_latest_checkpoint(
    path: Path,
    model: ModernTransformerLM,
    optimizer: torch.optim.Optimizer,
    mcfg: ModelConfig,
    tcfg: TrainConfig,
    step: int,
    best_val_loss: float,
    tokens_seen: int,
) -> None:
    """Publish-after-verify checkpoint write.

    Only publishes `path` after the serialized checkpoint re-parses and the
    recorded `step` matches the caller's argument. On any failure, the old
    `path` is left untouched. The previous known-good `path` is preserved as
    `path + ".prev"` BEFORE the atomic rename, so a subsequent resume has a
    fallback if the newly-published file is corrupted on disk later.

    Callers must invoke this ONLY from a post-optimizer.step() code point —
    saving from an outer `finally` after a mid-step exception can serialize
    partially-updated optimizer state. See the loop in main() for the single
    legitimate call site inside the step cadence.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".pt.tmp")
    prev_path = path.with_suffix(".pt.prev")
    payload = {
        "model_state_dict": model.clean_state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "rng_state": capture_rng_state(),
        "model_config": mcfg.to_dict(),
        "train_config": tcfg.__dict__,
        "step": step,
        "best_val_loss": best_val_loss,
        "tokens_seen": tokens_seen,
        "tokenizer": "gpt2",
    }
    # Write to the tmp file. If this raises mid-write, tmp_path is left on
    # disk but `path` is unchanged. Cleanup on failure.
    try:
        torch.save(payload, tmp_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    # Verify the published artifact by reloading and sanity-checking keys and
    # the step we just claimed. If verification fails the existing `path` is
    # NOT overwritten — the resume fallback at startup still has the previous
    # known-good file.
    try:
        verify = torch.load(tmp_path, map_location="cpu", weights_only=False)
    except Exception as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise RuntimeError(f"save_latest_checkpoint: verify reload failed: {exc}") from exc
    missing = [k for k in REQUIRED_CKPT_KEYS if k not in verify]
    if missing:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"save_latest_checkpoint: verify missing keys {missing}")
    if int(verify.get("step", -1)) != int(step):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"save_latest_checkpoint: verify step {verify.get('step')!r} != expected {step}"
        )
    # Preserve the previous known-good so resume has a fallback if the newly
    # published file is later corrupted on disk (bitflip, mid-copy during a
    # botched manual rsync, etc).
    if path.exists():
        try:
            path.replace(prev_path)
        except Exception:
            # If we can't preserve prev, still publish — losing the fallback
            # is strictly better than losing the newly verified checkpoint.
            pass
    tmp_path.replace(path)  # Atomic rename — path is either prev+tmp or new


def save_best_inference_checkpoint(
    path: Path,
    model: ModernTransformerLM,
    mcfg: ModelConfig,
    step: int,
    val_loss: float,
    tokens_seen: int,
) -> None:
    """Save lightweight BF16 weights (~615 MB on SSD) for fast Step 2D sample.py loading."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".pt.tmp")
    bf16_state = {k: v.detach().to(torch.bfloat16).cpu() for k, v in model.clean_state_dict().items()}
    torch.save(
        {
            "model_state_dict": bf16_state,
            "model_config": mcfg.to_dict(),
            "step": step,
            "val_loss": val_loss,
            "tokens_seen": tokens_seen,
            "tokenizer": "gpt2",
            "dtype": "bfloat16",
        },
        tmp_path,
    )
    tmp_path.replace(path)


# =============================================================================
# MAIN TRAINING LOOP
# =============================================================================
def main() -> None:
    defaults_m = ModelConfig()
    defaults_t = TrainConfig()

    parser = argparse.ArgumentParser(description="Train Step 2 Modern ~322M Transformer")
    parser.add_argument("--data-dir", type=str, default=defaults_t.data_dir)
    parser.add_argument("--checkpoint-dir", type=str, default=defaults_t.checkpoint_dir)
    parser.add_argument("--log-dir", type=str, default=defaults_t.log_dir)
    parser.add_argument("--max-steps", type=int, default=defaults_t.max_steps)
    parser.add_argument("--micro-batch", type=int, default=defaults_t.micro_batch_size)
    parser.add_argument("--grad-accum", type=int, default=defaults_t.grad_accum_steps)
    parser.add_argument("--eval-every", type=int, default=defaults_t.eval_every)
    parser.add_argument("--save-every", type=int, default=defaults_t.save_every)
    parser.add_argument("--warmup-steps", type=int, default=defaults_t.warmup_steps)
    parser.add_argument("--decay-steps", type=int, default=defaults_t.decay_steps)
    parser.add_argument("--max-lr", type=float, default=defaults_t.max_lr)
    parser.add_argument("--min-lr", type=float, default=defaults_t.min_lr)
    parser.add_argument("--weight-decay", type=float, default=defaults_t.weight_decay)
    parser.add_argument("--max-vram-gb", type=float, default=defaults_t.max_vram_gb)
    parser.add_argument("--context-len", type=int, default=None, help="Override ModelConfig.context_len (e.g. 4096)")
    parser.add_argument("--rope-theta", type=float, default=None, help="Override ModelConfig.rope_theta (e.g. 100000)")
    parser.add_argument("--seed", type=int, default=defaults_t.seed)
    parser.add_argument("--grad-ckpt", action="store_true", help="Enable activation checkpointing")
    parser.add_argument("--no-compile", action="store_true", help="Disable per-block torch.compile")
    parser.add_argument("--resume", action="store_true", help="Resume from <checkpoint-dir>/latest.pt")
    parser.add_argument(
        "--init-from",
        type=Path,
        default=None,
        help="Load weights ONLY from a checkpoint (fresh AdamW + step 0, for mid-training / SFT)",
    )
    parser.add_argument(
        "--preview-prompt",
        type=str,
        default="Once upon a time, there was a little girl named Lily.",
        help="Prompt printed at every eval interval to watch learning live",
    )
    args = parser.parse_args()

    if args.resume and args.init_from is not None:
        parser.error("Use either --resume or --init-from, not both.")

    # Opt-in CPU fallback for disposable tests ONLY. Production training uses
    # CUDA — this env var exists solely so tests/test_train_bin_sigint.py can
    # drive the real entry point on a machine whose GPU is busy with the live
    # trainer. Do NOT set it in any production launcher.
    if os.environ.get("SYMON_TRAIN_FORCE_CPU") == "1":
        device = torch.device("cpu")
        print("WARN: SYMON_TRAIN_FORCE_CPU=1 → CPU device (test mode; not for production use)")
    else:
        assert torch.cuda.is_available(), "CUDA GPU is required for Step 2 training!"
        device = torch.device("cuda")
        torch.backends.cuda.matmul.allow_tf32 = True

    mcfg = ModelConfig(
        context_len=args.context_len if args.context_len is not None else defaults_m.context_len,
        rope_theta=args.rope_theta if args.rope_theta is not None else defaults_m.rope_theta,
        use_grad_checkpoint=args.grad_ckpt,
    )
    tcfg = TrainConfig(
        data_dir=args.data_dir,
        checkpoint_dir=args.checkpoint_dir,
        log_dir=args.log_dir,
        max_steps=args.max_steps,
        micro_batch_size=args.micro_batch,
        grad_accum_steps=args.grad_accum,
        eval_every=args.eval_every,
        save_every=args.save_every,
        warmup_steps=args.warmup_steps,
        decay_steps=args.decay_steps,
        max_lr=args.max_lr,
        min_lr=args.min_lr,
        weight_decay=args.weight_decay,
        max_vram_gb=args.max_vram_gb,
        seed=args.seed,
        use_compile=not args.no_compile,
    )

    torch.manual_seed(tcfg.seed)
    np.random.seed(tcfg.seed)

    data_dir = Path(tcfg.data_dir)
    ckpt_dir = Path(tcfg.checkpoint_dir)
    latest_path = ckpt_dir / "latest.pt"
    best_path = ckpt_dir / "best.pt"

    train_mm = open_memmap(data_dir / "train.bin")
    val_mm = open_memmap(data_dir / "val.bin")
    enc = tiktoken.get_encoding("gpt2")

    tokens_per_step = tcfg.micro_batch_size * tcfg.grad_accum_steps * mcfg.context_len
    if device.type == "cuda":
        props = torch.cuda.get_device_properties(0)
        gpu_banner = f"{props.name} ({props.total_memory / (1024**3):.2f} GB VRAM)"
    else:
        gpu_banner = "CPU (SYMON_TRAIN_FORCE_CPU=1; test mode)"

    print("=" * 76)
    print("STEP 2C: MODERN ~322M TRANSFORMER TRAINER")
    print("=" * 76)
    print(f"GPU             : {gpu_banner}")
    print(f"Data shards     : {data_dir} (train={len(train_mm):,} tok | val={len(val_mm):,} tok)")
    print(
        f"Batch math      : micro={tcfg.micro_batch_size} x accum={tcfg.grad_accum_steps} "
        f"x ctx={mcfg.context_len} = {tokens_per_step:,} BPE tok/step"
    )
    print(
        f"Memory & speed  : grad_ckpt={mcfg.use_grad_checkpoint} | ce_chunk={tcfg.ce_chunk_size} | "
        f"compile={tcfg.use_compile} | VRAM cap={tcfg.max_vram_gb:.1f} GB"
    )

    # --- Resume, Init-From, or Fresh Start (ALWAYS load weights BEFORE compile_blocks!) ---
    start_step = 0
    best_val_loss = float("inf")
    tokens_seen = 0
    resume_ckpt = None
    init_state_dict = None

    if args.init_from is not None:
        print(f"\nInitializing weights only from {args.init_from} (fresh AdamW, step 0)...")
        mcfg, init_state_dict, src_meta = load_weights_only(
            args.init_from,
            context_len=args.context_len,
            rope_theta=args.rope_theta,
            grad_ckpt=args.grad_ckpt,
        )
        tokens_per_step = tcfg.micro_batch_size * tcfg.grad_accum_steps * mcfg.context_len
        print(
            f"  Loaded weights from step {src_meta.get('step', '?')} | "
            f"ctx={mcfg.context_len} | rope_theta={mcfg.rope_theta:g} | tok/step={tokens_per_step:,}"
        )
    elif args.resume:
        # --resume must either resume or fail. It MUST NOT silently start
        # fresh: that behaviour used to swallow a missing/corrupt checkpoint
        # directory and begin training from step 0, losing the entire prior
        # run without a visible failure. Use `load_resume_checkpoint` which
        # tries latest.pt, falls back to latest.pt.prev, and raises when
        # neither is valid.
        resume_ckpt, resume_src = load_resume_checkpoint(latest_path)
        print(f"\nResuming from {resume_src} ...")
        mcfg = ModelConfig.from_dict(resume_ckpt["model_config"])
        if args.context_len is not None:
            mcfg.context_len = args.context_len
        if args.rope_theta is not None:
            mcfg.rope_theta = args.rope_theta
        mcfg.use_grad_checkpoint = args.grad_ckpt
        tokens_per_step = tcfg.micro_batch_size * tcfg.grad_accum_steps * mcfg.context_len
        start_step = int(resume_ckpt["step"])
        best_val_loss = float(resume_ckpt["best_val_loss"])
        tokens_seen = int(resume_ckpt.get("tokens_seen", start_step * tokens_per_step))
        rng_restored = restore_rng_state(resume_ckpt.get("rng_state"))
        print(
            f"  Loaded step {start_step:,} | tokens_seen={tokens_seen:,} | "
            f"best_val_loss={best_val_loss:.4f} | rng_restored={rng_restored}"
        )

    model = ModernTransformerLM(mcfg).to(device)
    if init_state_dict is not None:
        model.load_state_dict(init_state_dict)
        del init_state_dict
    elif resume_ckpt is not None:
        clean_sd = {k.replace("._orig_mod.", "."): v for k, v in resume_ckpt["model_state_dict"].items()}
        model.load_state_dict(clean_sd)

    n_params = model.num_parameters()
    print(f"Model           : {n_params:,} params ({n_params / 1e6:.2f}M)")

    # Weight decay on 2D+ weight matrices only, never on 1D norms
    decay_params = [p for p in model.parameters() if p.dim() >= 2]
    nodecay_params = [p for p in model.parameters() if p.dim() < 2]
    optimizer = torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": tcfg.weight_decay},
            {"params": nodecay_params, "weight_decay": 0.0},
        ],
        lr=tcfg.max_lr,
        betas=(0.9, 0.95),
        fused=(device.type == "cuda"),  # fused AdamW is CUDA-only
    )
    if resume_ckpt is not None and "optimizer_state_dict" in resume_ckpt:
        optimizer.load_state_dict(resume_ckpt["optimizer_state_dict"])
    del resume_ckpt  # Free CPU RAM before training loop

    if tcfg.use_compile:
        print("Compiling Transformer blocks with Triton (step 1 will pause ~6-8s)...")
        model.compile_blocks()

    writer = SummaryWriter(log_dir=tcfg.log_dir)
    print(f"TensorBoard dir : {tcfg.log_dir}  (run: tensorboard --logdir step2/runs)")
    print(f"Checkpoints dir : {ckpt_dir}")
    print("-" * 76)

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    step = start_step
    interrupted = False  # set True in except KeyboardInterrupt; gates the summary write

    try:
        for step in range(start_step + 1, tcfg.max_steps + 1):
            t0 = time.perf_counter()

            # 1. Update WSD learning rate
            lr = get_wsd_lr(
                step, tcfg.max_steps, tcfg.warmup_steps, tcfg.decay_steps, tcfg.max_lr, tcfg.min_lr
            )
            for pg in optimizer.param_groups:
                pg["lr"] = lr

            # 2. Gradient accumulation loop (micro_batch x grad_accum = effective batch)
            optimizer.zero_grad(set_to_none=True)
            accum_loss = 0.0
            for _ in range(tcfg.grad_accum_steps):
                xb, yb = get_batch(train_mm, tcfg.micro_batch_size, mcfg.context_len, device)
                with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
                    _, loss, _ = model(xb, yb, ce_chunk_size=tcfg.ce_chunk_size)
                    scaled_loss = loss / tcfg.grad_accum_steps
                scaled_loss.backward()
                accum_loss += loss.item() / tcfg.grad_accum_steps

            grad_norm = float(torch.nn.utils.clip_grad_norm_(model.parameters(), tcfg.grad_clip))
            optimizer.step()
            if device.type == "cuda":
                torch.cuda.synchronize()

            dt = time.perf_counter() - t0
            tok_per_sec = tokens_per_step / max(dt, 1e-6)
            tokens_seen += tokens_per_step
            if device.type == "cuda":
                peak_gb = torch.cuda.max_memory_allocated() / (1024 ** 3)
                reserved_gb = torch.cuda.max_memory_reserved() / (1024 ** 3)
            else:
                peak_gb = 0.0
                reserved_gb = 0.0

            # Hard VRAM safety guard on first step
            if step == start_step + 1 and reserved_gb > tcfg.max_vram_gb:
                print(
                    f"\n[VRAM GUARD] Reserved {reserved_gb:.2f} GB exceeded cap {tcfg.max_vram_gb:.2f} GB! "
                    f"Re-run with --grad-ckpt or smaller --micro-batch."
                )
                break

            writer.add_scalar("train/loss", accum_loss, step)
            writer.add_scalar("train/lr", lr, step)
            writer.add_scalar("train/grad_norm", grad_norm, step)
            writer.add_scalar("perf/tok_per_sec", tok_per_sec, step)
            writer.add_scalar("vram/peak_alloc_gb", peak_gb, step)
            writer.add_scalar("vram/reserved_gb", reserved_gb, step)

            # Print every 5 steps (and step 1) so you see steady live progress
            if step == start_step + 1 or step % 5 == 0 or step == tcfg.max_steps:
                eta_min = ((tcfg.max_steps - step) * dt) / 60.0
                print(
                    f"step {step:4d}/{tcfg.max_steps} | loss {accum_loss:.3f} | lr {lr:.2e} | "
                    f"gnorm {grad_norm:.2f} | {tok_per_sec:,.0f} tok/s | "
                    f"VRAM {peak_gb:.2f}/{reserved_gb:.2f} GB | ETA {eta_min:.1f}m"
                )

            # Periodic validation + best checkpoint + live story preview
            if step % tcfg.eval_every == 0 or step == tcfg.max_steps:
                val_loss = evaluate_val_loss(model, val_mm, mcfg, tcfg, device)
                writer.add_scalar("val/loss", val_loss, step)
                ppl = math.exp(min(val_loss, 20.0))
                tag = ""
                if val_loss < best_val_loss:
                    best_val_loss = val_loss
                    save_best_inference_checkpoint(best_path, model, mcfg, step, val_loss, tokens_seen)
                    tag = f"  <-- NEW BEST (saved {best_path.name})"
                print(
                    f"  [EVAL step {step:4d}] val_loss {val_loss:.4f} (ppl {ppl:.2f}) | "
                    f"tokens_seen {tokens_seen/1e6:.1f}M{tag}"
                )
                sample_text = generate_preview(model, enc, args.preview_prompt, device)
                print(f"  [SAMPLE] {sample_text.replace(chr(10), ' ')}\n")

            # Periodic full resumable checkpoint
            if step % tcfg.save_every == 0 or step == tcfg.max_steps:
                save_latest_checkpoint(
                    latest_path, model, optimizer, mcfg, tcfg, step, best_val_loss, tokens_seen
                )
                print(f"  [CKPT] Saved resumable state -> {latest_path}")

    except KeyboardInterrupt:
        # Do NOT save on Ctrl+C. A KeyboardInterrupt can land anywhere in the
        # step body — before optimizer.step() (parameters not yet updated this
        # iteration) OR during optimizer.step() (fused AdamW mid-write, the
        # tensors are in an indeterminate state). Publishing EITHER state as
        # `latest.pt` would clobber the last verified periodic checkpoint
        # with an inconsistent one.
        #
        # The recovery point is the most recent save_every-boundary save,
        # which is the one still sitting at `latest_path` (or its preserved
        # fallback at `latest.pt.prev`). Resume with:
        #     python learn_by_bin/train_bin.py --resume ...
        interrupted = True
        print(
            f"\n[Ctrl+C] Interrupted at step {step}. NOT saving — would risk clobbering "
            f"the last verified checkpoint with an in-flight step's state."
        )
        print(
            f"  Last verified periodic save: {latest_path} (save-every={tcfg.save_every}). "
            f"Resume from there."
        )

    finally:
        # Do NOT save here. A save in the outer `finally` can serialize state
        # from the middle of an optimizer.step() call (e.g. an OOM inside the
        # fused AdamW kernel leaves parameters and optimizer-state tensors
        # partially updated). Publishing that as `latest.pt` would overwrite
        # the last verified full-step checkpoint with poisoned state. The last
        # successful save_every-boundary save is the correct recovery point;
        # resume from `latest.pt` (or the preserved `latest.pt.prev` fallback).
        writer.close()

    # Skip the "finished" summary + print on a handled Ctrl+C: an interrupted
    # run is NOT a completed run, and writing run_summary.json claiming so
    # (plus the "Training finished!" print) would be misleading. The periodic
    # save-every summary already captured the last verified step. Exit 130
    # (128 + SIGINT) so pipeline wrappers that use `set -e` stop at this
    # stage and do NOT advance to SFT / export; exiting 0 would silently
    # look like a completed training stage.
    if interrupted:
        print("\nInterrupted run; run_summary.json NOT updated (last verified step still on disk).")
        sys.exit(130)

    # Save concise run summary + exact environment metadata JSON for reproducibility
    summary = {
        "final_step": step,
        "tokens_seen": tokens_seen,
        "best_val_loss": round(best_val_loss, 4) if math.isfinite(best_val_loss) else None,
        "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / (1024 ** 3), 2) if device.type == "cuda" else 0.0,
        "reserved_gb": round(torch.cuda.max_memory_reserved() / (1024 ** 3), 2) if device.type == "cuda" else 0.0,
        "env_metadata": collect_env_metadata(mcfg, tcfg),
    }
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    (ckpt_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nTraining finished! Summary:", json.dumps({k: v for k, v in summary.items() if k != "env_metadata"}))


if __name__ == "__main__":
    main()
