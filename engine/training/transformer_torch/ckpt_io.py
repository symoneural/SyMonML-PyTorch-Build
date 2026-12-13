"""Checkpoint serialization, verification, RNG snapshots, and environment metadata for train_bin."""

from __future__ import annotations

import platform
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import torch

if __package__:
    from .config_322m import ModelConfig, TrainConfig
    from .transformer_322m import ModernTransformerLM
else:
    from config_322m import ModelConfig, TrainConfig
    from transformer_322m import ModernTransformerLM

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


def collect_env_metadata(mcfg: ModelConfig, tcfg: TrainConfig) -> dict[str, Any]:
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


def capture_rng_state() -> dict[str, Any]:
    """Capture Python/NumPy/PyTorch/CUDA RNG states for exact resume reproducibility."""
    state: dict[str, Any] = {
        "torch": torch.get_rng_state(),
        "numpy": np.random.get_state(),
    }
    if torch.cuda.is_available():
        state["torch_cuda"] = torch.cuda.get_rng_state()
    return state


def restore_rng_state(state: dict[str, Any] | None) -> bool:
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
    torch_mod: Any = None,
) -> tuple[ModelConfig, dict[str, torch.Tensor], dict]:
    """Load ONLY model weights from a checkpoint (for --init-from) with stripped `_orig_mod` keys."""
    tmod = torch_mod or torch
    if not ckpt_path.is_file():
        raise FileNotFoundError(f"Init checkpoint not found: {ckpt_path}")
    ckpt = tmod.load(ckpt_path, map_location="cpu", weights_only=False)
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


def load_resume_checkpoint(latest_path: Path, *, torch_mod: Any = None) -> tuple[dict, Path]:
    """Load a resumable checkpoint, preferring latest.pt and falling back to latest.pt.prev."""
    tmod = torch_mod or torch
    prev_path = latest_path.with_suffix(".pt.prev")
    last_err: str | None = None
    for candidate in (latest_path, prev_path):
        if not candidate.exists():
            continue
        try:
            ckpt = tmod.load(candidate, map_location="cpu", weights_only=False)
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


def save_latest_checkpoint(
    path: Path,
    model: ModernTransformerLM,
    optimizer: torch.optim.Optimizer,
    mcfg: ModelConfig,
    tcfg: TrainConfig,
    step: int,
    best_val_loss: float,
    tokens_seen: int,
    *,
    torch_mod: Any = None,
) -> None:
    """Publish-after-verify checkpoint write preserving `latest.pt.prev` before atomic rename."""
    tmod = torch_mod or torch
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
    try:
        tmod.save(payload, tmp_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    try:
        verify = tmod.load(tmp_path, map_location="cpu", weights_only=False)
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
    if path.exists():
        try:
            path.replace(prev_path)
        except Exception:
            pass
    tmp_path.replace(path)


def save_best_inference_checkpoint(
    path: Path,
    model: ModernTransformerLM,
    mcfg: ModelConfig,
    step: int,
    val_loss: float,
    tokens_seen: int,
    *,
    torch_mod: Any = None,
) -> None:
    """Save lightweight BF16 weights for fast Step 2D sample.py loading."""
    tmod = torch_mod or torch
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".pt.tmp")
    bf16_state = {k: v.detach().to(tmod.bfloat16).cpu() for k, v in model.clean_state_dict().items()}
    tmod.save(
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
