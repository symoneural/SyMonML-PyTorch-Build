#!/usr/bin/env python3
"""
training/engines/multimodal_omni/vlm_describe.py
================================================
First-party compact Vision-Language runner for `symon-describe` (`IMAGE -> TEXT`,
first-party visual-language spec in REV 03).

Reuses `OmniConfig` + `OmniTransformerLM` (`--no-audio` vision patch projector +
causal text decoder) and evaluates grounded captions/Q&A alongside unanswerable
question rejection so fabricated readings are penalized.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import torch

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from omni_model import OmniConfig, OmniTransformerLM  # noqa: E402

ABSTAIN_TOKEN_ID = 1  # Reserved token representing explicit refusal when fact is not visible


def _build_vqa_sample(seed: int, *, unanswerable: bool = False) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, dict[str, Any]]:
    rng = np.random.default_rng(seed)
    color_idx = int(rng.integers(0, 3))
    palette = ((0.85, 0.2, 0.2), (0.2, 0.8, 0.25), (0.2, 0.45, 0.9))
    names = ("red", "green", "blue")
    img = torch.full((1, 3, 32, 32), 0.08, dtype=torch.float32)
    r, g, b = palette[color_idx]
    img[0, 0, 8:24, 8:24] = r
    img[0, 1, 8:24, 8:24] = g
    img[0, 2, 8:24, 8:24] = b

    prompt = [10, 11, 12, 13] if not unanswerable else [10, 99, 100, 101]
    answer = [20 + color_idx, 30] if not unanswerable else [ABSTAIN_TOKEN_ID, 2]
    seq = prompt + answer
    x = torch.tensor([seq[:-1]], dtype=torch.long)
    y = torch.full((1, len(seq) - 1), -100, dtype=torch.long)
    y[0, len(prompt) - 1 :] = torch.tensor(seq[len(prompt) :], dtype=torch.long)
    meta = {"color": names[color_idx], "unanswerable": unanswerable, "expected_first_token": answer[0]}
    return img, x, y, meta


def run_describe_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Symon Describe Compact VLM Runner (multimodal_omni)")
    parser.add_argument("--mode", choices=("check", "smoke", "train", "eval", "export"), default="check")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    args = parser.parse_args(argv)

    dev_choice = os.environ.get("SYMON_TRAINING_DEVICE", "auto").lower() if args.device == "auto" else args.device
    device = torch.device("cpu" if dev_choice == "cpu" else ("cuda" if (dev_choice == "cuda" or torch.cuda.is_available()) else "cpu"))

    cfg = OmniConfig(
        vocab_size=256,
        context_len=64,
        d_model=128,
        n_layers=2,
        n_heads=4,
        n_kv_heads=2,
        image_size=32,
        patch_size=16,
        enable_audio=False,
    )
    model = OmniTransformerLM(cfg).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=5e-4)

    ckpt_dir = args.model_dir / "checkpoints"
    runs_dir = args.model_dir / "runs"
    exp_dir = args.model_dir / "exports"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    latest_ckpt = ckpt_dir / "latest.pt"
    if args.mode in ("eval", "export") and latest_ckpt.is_file():
        ckpt = torch.load(latest_ckpt, map_location="cpu", weights_only=False)
        model.load_state_dict(ckpt["model_state_dict"])

    steps = 2 if args.mode == "check" else (0 if args.mode in ("eval", "export") else max(2, int(args.steps)))
    losses: list[float] = []
    t0 = time.perf_counter()

    for step in range(1, steps + 1):
        model.train()
        opt.zero_grad(set_to_none=True)
        img, x, y, _ = _build_vqa_sample(step, unanswerable=(step % 3 == 0))
        _, loss, _ = model(x.to(device), images=img.to(device), targets=y.to(device))
        assert loss is not None and torch.isfinite(loss)
        loss.backward()
        opt.step()
        losses.append(round(float(loss.item()), 4))
        if step == 1 or step == steps or step % 5 == 0:
            print(f"step {step:4d}/{steps} | loss {losses[-1]:.4f} | grounded_vlm=True | device={device.type}", flush=True)

    model.eval()
    grounded_ok = 0
    abstain_ok = 0
    with torch.no_grad():
        for i in range(4):
            img, x, _, meta = _build_vqa_sample(900 + i, unanswerable=False)
            logits, _, _ = model(x[:, :4].to(device), images=img.to(device))
            if int(logits[0, -1].argmax().item()) == int(meta["expected_first_token"]):
                grounded_ok += 1
        for i in range(4):
            img, x, _, meta = _build_vqa_sample(950 + i, unanswerable=True)
            logits, _, _ = model(x[:, :4].to(device), images=img.to(device))
            if int(logits[0, -1].argmax().item()) == ABSTAIN_TOKEN_ID:
                abstain_ok += 1

    held_out = {
        "task": "describe",
        "grounded_fact_acc": round(grounded_ok / 4.0, 3),
        "unanswerable_abstain_acc": round(abstain_ok / 4.0, 3),
        "scope": "narrow first-party captions, grounded Q&A, and unanswerable rejection",
    }
    if args.mode in ("smoke", "train", "eval"):
        (runs_dir / "held_out_eval.json").write_text(json.dumps(held_out, indent=2) + "\n", encoding="utf-8")

    if args.mode != "check" and steps > 0:
        payload = {
            "engine": "multimodal_omni",
            "task": "describe",
            "step": steps,
            "model_config": cfg.to_dict(),
            "model_state_dict": model.state_dict(),
        }
        torch.save(payload, latest_ckpt)
        torch.save(payload, ckpt_dir / "best.pt")

    exp_path = None
    if args.mode in ("smoke", "train", "export"):
        exp_dir.mkdir(parents=True, exist_ok=True)
        exp_path = exp_dir / "symon-describe.safetensors"
        from safetensors.torch import save_file

        state = {k: v.detach().cpu().to(torch.bfloat16).contiguous() for k, v in model.state_dict().items()}
        save_file(state, str(exp_path), metadata={"model_id": "symon-describe", "engine": "multimodal_omni"})

    result = {
        "engine": "multimodal_omni",
        "task": "describe",
        "model_id": "symon-describe",
        "mode": args.mode,
        "steps_run": steps,
        "params": model.num_parameters(),
        "loss_start": losses[0] if losses else None,
        "loss_end": losses[-1] if losses else None,
        "held_out": held_out,
        "export_path": str(exp_path) if exp_path else None,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "device": str(device),
    }
    if args.mode != "check":
        (ckpt_dir / "run_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"[multimodal_omni:describe] OK params={result['params']} held_out={json.dumps(held_out)}", flush=True)
    return result


if __name__ == "__main__":
    run_describe_cli()
