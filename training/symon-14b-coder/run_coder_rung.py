#!/usr/bin/env python3
"""
training/symon-14b-coder/run_coder_rung.py
==========================================
Unified 100% first-party, hardware- and curriculum-adaptive runner for the
Symon-Coder progressive ladder:
  symon-coder-a (322M 4K SFT+DPO) -> symon-coder-b (322M FIM + Unit-Test RL) ->
  symon-coder-c (560M Scratch Dense) -> symon-coder-d (1.16B Scratch w/ Host RAM AdamW) ->
  symon-coder-e (2.96B FSDP) -> symon-coder-f (6.93B FSDP) -> symon-14b-coder (14.04B FSDP)

Receptive adaptation rather than a static textbook loop:
  - GPUReceptiveTuner: dynamically fills RTX 5070 Ti VRAM (~68-84% envelope),
    disables wasteful activation recomputation when VRAM allows, compiles
    blocks dynamically (`dynamic=True`) for zero-repack batch scaling (`micro_batch`),
    adapts gradient accumulation to keep optimizer step size stable, and recovers
    cleanly from OOM or thermal pressure.
  - AdaptiveCurriculumScheduler: packs full-context FIM + OpenCodeInstruct blocks
    (zero 1x62 token starvation), tracks stream EMA losses & loss velocity across
    pretrain / packed code+FIM / val, drives plasticity-aware WSD+cosine LR, and runs
    KV-cached GRPO unit-test RL across 20 deterministic challenges with self-taught
    passing solution replay.

Zero third-party base weights; every trained artifact emits native SymonForCausalLM / `symon` GGUF
under SymonSaysLLC Proprietary License 1.0.
"""

from __future__ import annotations

import os

# Configure allocator & Triton fusion BEFORE importing torch.
os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import json
import math
import mmap
import random
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import tiktoken
import torch
import torch.nn as nn
import torch.nn.functional as F

RUNG_DIR = Path(__file__).resolve().parent
TRAINING_ROOT = RUNG_DIR.parent
REPO_ROOT = TRAINING_ROOT.parent
ENGINE_TORCH = REPO_ROOT / "engine" / "training" / "transformer_torch"
LADDER_PATH = RUNG_DIR / "ladder.json"

for p in (str(RUNG_DIR), str(ENGINE_TORCH), str(TRAINING_ROOT / "symon-322m-instruct" / "sft")):
    if p not in sys.path:
        sys.path.insert(0, p)

from coder_adaptive import (  # noqa: E402
    AdaptiveCurriculumScheduler,
    CPUOffloadedAdamW,
    GPUReceptiveTuner,
)
from coder_tasks import (  # noqa: E402
    CODE_SEP,
    FIM_MIDDLE,
    FIM_PREFIX,
    FIM_SUFFIX,
    LADDER_PATH,
    UNIT_TEST_TASKS,
    build_fim_cache as _build_fim_cache,
    build_fim_example,
    evaluate_python_verifier,
    extract_item_xy as _extract_item_xy,
    get_rung_spec,
    load_ladder,
    pack_examples_to_blocks as _pack_examples_to_blocks,
)
from config_322m import ModelConfig  # noqa: E402
from provenance import enforce_first_party_provenance, write_provenance_artifacts  # noqa: E402
from transformer_322m import ModernTransformerLM  # noqa: E402


def _meta_param_count(mcfg: ModelConfig) -> int:
    with torch.device("meta"):
        m = ModernTransformerLM(mcfg)
        return sum(p.numel() for p in m.parameters())


@torch.no_grad()
def _kv_generate_completion(
    model: ModernTransformerLM,
    prompt_t: torch.Tensor,
    *,
    ctx_limit: int,
    max_gen_tokens: int,
    temp: float,
    eos_id: int = 50256,
) -> torch.Tensor:
    """Fast O(1)-per-token KV-cached rollout reusing ModernTransformerLM's cache."""
    raw_model = model
    kv_caches: list[Any] = [None] * raw_model.cfg.n_layers
    device = prompt_t.device
    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
        logits, _, kv_caches = raw_model(prompt_t, targets=None, kv_caches=kv_caches, start_pos=0)

    tokens = [prompt_t[0]]
    cur_pos = int(prompt_t.size(1))
    for _ in range(max_gen_tokens):
        if cur_pos >= ctx_limit:
            break
        next_logits = logits[:, -1, :] / max(temp, 1e-5)
        probs = F.softmax(next_logits.float(), dim=-1)
        nxt = torch.multinomial(probs, num_samples=1)
        tokens.append(nxt.view(-1))
        if int(nxt.item()) == eos_id:
            break
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
            logits, _, kv_caches = raw_model(nxt, targets=None, kv_caches=kv_caches, start_pos=cur_pos)
        cur_pos += 1
    return torch.cat(tokens, dim=0)


def _run_rl_step(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    device: torch.device,
    *,
    ctx_limit: int,
    max_gen_tokens: int = 128,
    self_taught_pool: list[dict[str, torch.Tensor]] | None = None,
    curriculum: AdaptiveCurriculumScheduler | None = None,
    loss_weight: float = 0.25,
) -> tuple[torch.Tensor, float, bool]:
    """Sample 4 KV-cached completions per hard challenge and stream GRPO gradients 1 rollout at a time."""
    if device.type == "cuda":
        torch.cuda.empty_cache()
    task = curriculum.pick_rl_task(UNIT_TEST_TASKS) if curriculum is not None else random.choice(UNIT_TEST_TASKS)
    prompt_ids = enc.encode(task["prompt"], allowed_special="all")
    prompt_t = torch.tensor([prompt_ids], dtype=torch.long, device=device)

    completions: list[torch.Tensor] = []
    rewards: list[float] = []
    model.eval()
    for temp in (0.2, 0.5, 0.8, 1.0):
        seq = _kv_generate_completion(
            model,
            prompt_t,
            ctx_limit=ctx_limit,
            max_gen_tokens=max_gen_tokens,
            temp=temp,
            eos_id=enc.eot_token,
        )
        gen_ids = seq[len(prompt_ids) :].tolist()
        text = enc.decode(gen_ids)
        r = evaluate_python_verifier(text, task["tests"])
        completions.append(seq)
        rewards.append(r)
        if r >= 1.0 and self_taught_pool is not None and seq.numel() >= 20:
            y_lbl = seq[1:].clone().cpu()
            y_lbl[: max(0, len(prompt_ids) - 1)] = -100
            x_seq = seq[:-1].cpu()
            if (y_lbl >= 0).any():
                self_taught_pool.append({"x": x_seq, "y": y_lbl})
                if len(self_taught_pool) > 512:
                    self_taught_pool.pop(0)

    model.train()
    mean_r = float(sum(rewards) / max(1, len(rewards)))
    if curriculum is not None:
        curriculum.record_task_outcome(task["id"], mean_r)
    r_t = torch.tensor(rewards, dtype=torch.float32, device=device)
    has_signal = float(r_t.std().item()) >= 1e-6
    if not has_signal:
        return torch.zeros((), device=device), mean_r, False
    adv = (r_t - r_t.mean()) / (r_t.std() + 1e-6)
    valid_items: list[tuple[torch.Tensor, torch.Tensor, torch.Tensor]] = []
    max_seq_t = 0
    for seq, a in zip(completions, adv):
        if seq.numel() <= len(prompt_ids) + 1:
            continue
        raw_x = seq[:-1][:ctx_limit]
        raw_y = seq[1 : 1 + raw_x.numel()].clone()
        raw_y[: max(0, len(prompt_ids) - 1)] = -100
        if (raw_y >= 0).any():
            valid_items.append((raw_x, raw_y, a))
            max_seq_t = max(max_seq_t, int(raw_x.numel()))
    if not valid_items:
        return torch.zeros((), device=device), mean_r, False

    bucket_t = min(ctx_limit, max(256, ((max_seq_t + 255) // 256) * 256))
    n_valid = len(valid_items)
    applied = False
    if device.type == "cuda":
        torch.cuda.empty_cache()
    for raw_x, raw_y, a in valid_items:
        pad_n = bucket_t - int(raw_x.numel())
        if pad_n > 0:
            x = torch.cat([raw_x, torch.full((pad_n,), enc.eot_token, dtype=torch.long, device=device)]).unsqueeze(0)
            y = torch.cat([raw_y, torch.full((pad_n,), -100, dtype=torch.long, device=device)])
        else:
            x = raw_x.unsqueeze(0)
            y = raw_y
        try:
            with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
                logits, _, _ = model(x)
            valid_mask = y >= 0
            # Slice only completion positions before casting to float32 to save ~4x VRAM
            logits_v = logits[0][valid_mask].float()
            y_v = y[valid_mask]
            del logits
            logp_v = F.log_softmax(logits_v, dim=-1)
            tok_lp = logp_v.gather(-1, y_v.unsqueeze(-1)).squeeze(-1).mean()
            loss_i = -(a / float(n_valid)) * float(loss_weight) * tok_lp
            loss_i.backward()
            del logits_v, logp_v, tok_lp, loss_i
            applied = True
        except torch.cuda.OutOfMemoryError:
            if device.type == "cuda":
                torch.cuda.empty_cache()
            print("[WARN] RL backward rollout hit CUDA VRAM limit; skipped rollout cleanly.", flush=True)
            break
    return torch.zeros((), device=device), mean_r, applied


def _sample_memmap_batch(
    mm: np.memmap,
    ctx_len: int,
    micro_batch: int,
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Slice contiguous full-context pretrain sequences from persistent memmap cleanly."""
    hi = len(mm) - ctx_len - 2
    starts = np.random.randint(0, hi, size=micro_batch)
    x_np = np.stack([mm[s : s + ctx_len].astype(np.int64) for s in starts])
    y_np = np.stack([mm[s + 1 : s + 1 + ctx_len].astype(np.int64) for s in starts])
    x_t = torch.from_numpy(x_np)
    y_t = torch.from_numpy(y_np)
    if device.type == "cuda":
        return x_t.pin_memory().to(device, non_blocking=True), y_t.pin_memory().to(device, non_blocking=True)
    return x_t.to(device), y_t.to(device)


def _sample_packed_code_batch(
    pack_x: torch.Tensor,
    pack_y: torch.Tensor,
    micro_batch: int,
    device: torch.device,
    *,
    hard_pool: list[int] | None = None,
) -> tuple[torch.Tensor, torch.Tensor, list[int]]:
    """Sample full-context packed Code+FIM blocks with ~35% online hard-example replay."""
    n_blocks = int(pack_x.size(0))
    n_hard = min(max(1, micro_batch // 3), len(hard_pool)) if (hard_pool and len(hard_pool) >= 4) else 0
    if n_hard > 0 and hard_pool is not None:
        hard_picks = torch.tensor(random.sample(hard_pool, n_hard), dtype=torch.long)
        uni_picks = torch.randint(0, n_blocks, (micro_batch - n_hard,))
        idx = torch.cat([hard_picks, uni_picks], dim=0)
    else:
        idx = torch.randint(0, n_blocks, (micro_batch,))
    x_t = pack_x[idx].to(torch.long)
    y_t = pack_y[idx].to(torch.long)
    idx_list = [int(i) for i in idx.tolist()]
    if device.type == "cuda":
        return x_t.pin_memory().to(device, non_blocking=True), y_t.pin_memory().to(device, non_blocking=True), idx_list
    return x_t.to(device), y_t.to(device), idx_list


@torch.no_grad()
def _evaluate_val_loss(
    model: ModernTransformerLM,
    val_mm: np.memmap | None,
    ctx_len: int,
    device: torch.device,
    *,
    batches: int = 4,
) -> float | None:
    if val_mm is None or len(val_mm) <= ctx_len + 4:
        return None
    model.eval()
    losses: list[float] = []
    step_stride = max(1, (len(val_mm) - ctx_len - 2) // batches)
    for bi in range(batches):
        s = (bi * step_stride) % max(1, len(val_mm) - ctx_len - 2)
        xb = torch.from_numpy(val_mm[s : s + ctx_len].astype(np.int64)).unsqueeze(0).to(device)
        yb = torch.from_numpy(val_mm[s + 1 : s + 1 + ctx_len].astype(np.int64)).unsqueeze(0).to(device)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
            _, loss, _ = model(xb, yb, ce_chunk_size=1024)
        if loss is not None:
            losses.append(float(loss.item()))
    model.train()
    return (sum(losses) / len(losses)) if losses else None


def _save_rung_checkpoint(
    *,
    ckpt_dir: Path,
    model: ModernTransformerLM,
    optimizer: Any,
    mcfg: ModelConfig,
    spec: dict[str, Any],
    step: int,
    best_loss: float,
    tuner: GPUReceptiveTuner,
    curriculum: AdaptiveCurriculumScheduler,
    val_loss: float | None = None,
) -> None:
    """Publish atomic checkpoint (preserving .pt.prev) with full optimizer + RNG + adaptive state."""
    latest_pt = ckpt_dir / "latest.pt"
    prev_pt = ckpt_dir / "latest.pt.prev"
    raw_model = model.module if hasattr(model, "module") else model
    rng_state = {
        "torch": torch.get_rng_state(),
        "numpy": np.random.get_state(),
        "torch_cuda": torch.cuda.get_rng_state() if torch.cuda.is_available() else None,
    }
    payload = {
        "step": step,
        "best_val_loss": float(best_loss),
        "last_val_loss": float(val_loss) if val_loss is not None else None,
        "model_config": mcfg.to_dict(),
        "model_state_dict": raw_model.clean_state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "rng_state": rng_state,
        "adaptive_state": {"tuner": tuner.state_dict(), "curriculum": curriculum.state_dict()},
    }
    tmp_p = ckpt_dir / ".latest.tmp"
    torch.save(payload, tmp_p)
    if latest_pt.is_file():
        try:
            latest_pt.replace(prev_pt)
        except OSError:
            pass
    tmp_p.replace(latest_pt)

    is_best = (float(val_loss) <= float(best_loss)) if val_loss is not None else (not (ckpt_dir / "best.pt").is_file())
    if is_best:
        best_payload = {k: v for k, v in payload.items() if k != "optimizer_state_dict"}
        tmp_b = ckpt_dir / ".best.tmp"
        torch.save(best_payload, tmp_b)
        tmp_b.replace(ckpt_dir / "best.pt")

    summary = {
        "rung": spec["id"],
        "model_name": spec["name"],
        "final_step": step,
        "best_val_loss": round(float(best_loss), 4),
        "adaptive_tuner": tuner.state_dict(),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    (ckpt_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Symon-Coder Adaptive Ladder Runner (Rungs A..G -> symon-14b-coder)")
    parser.add_argument("--rung", required=True, help="Rung ID from training/symon-14b-coder/ladder.json")
    parser.add_argument("--mode", choices=("check", "prepare", "train", "fim-rl", "eval", "export"), default="check")
    parser.add_argument("--steps", type=int, default=0, help="Override training steps (0 = rung default)")
    parser.add_argument("--save-every", type=int, default=200)
    parser.add_argument("--lr", type=float, default=2.2e-4)
    parser.add_argument("--device", default="auto")
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--no-compile", action="store_true", help="Disable per-block dynamic torch.compile")
    parser.add_argument("--no-adapt", action="store_true", help="Disable dynamic micro-batch VRAM scaling")
    args = parser.parse_args()

    spec = get_rung_spec(args.rung)
    mcfg = ModelConfig.from_dict(spec["model_config"])
    plan = spec["train_plan"]
    rung_root = RUNG_DIR / "rungs" / args.rung
    data_dir = rung_root / "data"
    ckpt_dir = rung_root / "checkpoints"
    runs_dir = rung_root / "runs"
    exp_dir = rung_root / "exports"
    for d in (data_dir, ckpt_dir, runs_dir, exp_dir):
        d.mkdir(parents=True, exist_ok=True)

    exact_params = _meta_param_count(mcfg)
    print("============================================================================")
    print(f"SYMON-CODER LADDER | Rung {spec['rung']} ({spec['id']}) | mode={args.mode}")
    print(f"Architecture  : {exact_params:,} params ({exact_params/1e9:.2f}B) | L={mcfg.n_layers} d={mcfg.d_model} ctx={mcfg.context_len}")
    print(f"Hardware Tier : {spec['hardware_tier']}")
    print("Ownership     : SymonSaysLLC Proprietary License 1.0 | external_base_weights=False")
    print("============================================================================")

    if args.mode == "check":
        sample_fim = build_fim_example("def add(a, b):\n    total = a + b\n    return total\n", random.Random(7))
        assert sample_fim is not None and FIM_PREFIX in sample_fim[0] and FIM_MIDDLE in sample_fim[0]
        pass_r = evaluate_python_verifier(UNIT_TEST_TASKS[0]["code"], UNIT_TEST_TASKS[0]["tests"])
        fail_r = evaluate_python_verifier("def sum_even(nums): return -999\n", UNIT_TEST_TASKS[0]["tests"])
        assert pass_r == 1.0 and fail_r < 0.0, (pass_r, fail_r)

        # Verify sequence packing & KV-cached RL helper on tiny model
        dev = torch.device("cuda" if (args.device == "auto" and torch.cuda.is_available()) else "cpu")
        tiny = ModelConfig(vocab_size=2048, context_len=64, d_model=128, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=384, use_grad_checkpoint=False)
        tm = ModernTransformerLM(tiny).to(dev, dtype=torch.bfloat16 if dev.type == "cuda" else torch.float32)
        if dev.type == "cuda" and not args.no_compile:
            for i in range(len(tm.blocks)):
                tm.blocks[i] = torch.compile(tm.blocks[i], dynamic=True)
        x = torch.randint(0, tiny.vocab_size, (2, 32), device=dev)
        y = torch.roll(x, shifts=-1, dims=1)
        _, loss, _ = tm(x, y, ce_chunk_size=16)
        assert loss is not None and torch.isfinite(loss)
        loss.backward()
        seq = _kv_generate_completion(tm, x[:1, :8], ctx_limit=64, max_gen_tokens=6, temp=0.7)
        assert seq.numel() >= 8
        px, py = _pack_examples_to_blocks([{"x": x[0].cpu(), "y": y[0].cpu()}, {"x": x[1].cpu(), "y": y[1].cpu()}], 64)
        assert px.shape[1] == 64 and py.shape[1] == 64
        print(f"[PASS] check OK: meta_params={exact_params:,}, tasks={len(UNIT_TEST_TASKS)}, fim=OK, kv_rl=OK, pack=OK, device={dev.type}")
        return 0

    if args.mode == "prepare":
        fim_cache = _build_fim_cache(data_dir / "fim_code_cache.pt", mcfg.context_len)
        pretrain_bin = TRAINING_ROOT / "symon-322m-instruct/pretrain/data/train.bin"
        meta = {
            "rung": spec["id"],
            "exact_params": exact_params,
            "fim_cache": str(fim_cache),
            "pretrain_bin": str(pretrain_bin) if pretrain_bin.is_file() else None,
            "init_from": spec.get("init_from"),
            "prepared_utc": datetime.now(timezone.utc).isoformat(),
        }
        (data_dir / "rung_manifest.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        print(f"[PASS] prepared {spec['id']} -> {fim_cache}")
        return 0

    if args.mode == "eval":
        scores = [evaluate_python_verifier(t["code"], t["tests"]) for t in UNIT_TEST_TASKS]
        report = {
            "rung": spec["id"],
            "unit_test_tasks": len(scores),
            "reference_pass_rate": sum(s == 1.0 for s in scores) / len(scores),
        }
        (runs_dir / "eval_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"[PASS] eval verifier suite: {report}")
        return 0

    if args.mode == "export":
        ckpt = args.checkpoint or (ckpt_dir / "best.pt")
        if not ckpt.is_file():
            print(f"[FAIL] No checkpoint found at {ckpt}", file=sys.stderr)
            return 2
        cmd = [
            sys.executable,
            str(ENGINE_TORCH / "export_hf_and_gguf.py"),
            "--checkpoint",
            str(ckpt),
            "--out-dir",
            str(exp_dir / f"{spec['id'].replace('-', '_')}_symon"),
            "--model-name",
            f"Symon-{spec['rung']}-{spec['target_params_label']}",
        ]
        llama_dir = REPO_ROOT / "engine/cpp/src/llama.cpp"
        if llama_dir.is_dir():
            cmd.extend(["--llama-cpp-dir", str(llama_dir)])
        return subprocess.run(cmd).returncode

    # --- Training / Adaptive FIM-RL Modes ---
    world_size = int(os.environ.get("WORLD_SIZE", "1"))
    use_fsdp = bool(plan.get("distributed"))
    if use_fsdp and world_size < 2:
        mem_total_kb = int(
            next((ln.split()[1] for ln in Path("/proc/meminfo").read_text().splitlines() if ln.startswith("MemTotal:")), "0")
        )
        # Single-GPU + 94 GiB host DDR4 offload commissioning mode for up to 3.2B parameters (e.g. symon-coder-e)
        if exact_params <= 3_200_000_000 and mem_total_kb >= 72 * 1024 * 1024 and torch.cuda.is_available():
            use_fsdp = False
            mcfg.use_grad_checkpoint = True
            mcfg.context_len = min(mcfg.context_len, 4096)
            plan = {
                **plan,
                "distributed": False,
                "optimizer_offload": "cpu",
                "micro_batch": 1,
                "grad_accum": max(32, int(plan.get("grad_accum", 32))),
            }
            print(
                f"[SINGLE-BOX MAX-SPEC] Enabling 94 GiB Host-RAM CPUOffloadedAdamW for {spec['id']} "
                f"({exact_params:,} params, ctx={mcfg.context_len}, grad_ckpt=True, mb=1, accum={plan['grad_accum']}).",
                flush=True,
            )
        else:
            bf16_gb = exact_params * 2 / (1024**3)
            print(
                f"[HARDWARE GATE] {spec['id']} ({exact_params:,} params, {bf16_gb:.2f} GiB BF16 weights alone) "
                f"requires multi-GPU FSDP ({spec['hardware_tier']}).\n"
                f"Launch cleanly on cluster via:\n"
                f"  torchrun --nnodes=<N> --nproc_per_node=8 {__file__} --rung {spec['id']} --mode train",
                file=sys.stderr,
            )
            return 2

    if use_fsdp and world_size >= 2:
        import torch.distributed as dist
        from torch.distributed.fsdp import FullyShardedDataParallel as FSDP

        if not dist.is_initialized():
            dist.init_process_group("nccl")
        local_rank = int(os.environ.get("LOCAL_RANK", "0"))
        torch.cuda.set_device(local_rank)
        device = torch.device("cuda", local_rank)
    else:
        device = torch.device("cuda" if (args.device != "cpu" and torch.cuda.is_available()) else "cpu")

    torch.set_float32_matmul_precision("high")
    torch.backends.cuda.matmul.allow_tf32 = True

    offload = plan.get("optimizer_offload") == "cpu"
    # On <900M single-GPU models, bypass redundant activation recompute when VRAM headroom is wide
    if device.type == "cuda" and not offload and not use_fsdp and exact_params < 900_000_000:
        mcfg.use_grad_checkpoint = False

    fim_packed_path = _build_fim_cache(data_dir / "fim_code_cache.pt", mcfg.context_len)
    packed_blob = torch.load(fim_packed_path, map_location="cpu", weights_only=False)
    pack_x: torch.Tensor = packed_blob["x"]
    pack_y: torch.Tensor = packed_blob["y"]

    pretrain_bin = TRAINING_ROOT / "symon-322m-instruct/pretrain/data/train.bin"
    val_bin = TRAINING_ROOT / "symon-322m-instruct/pretrain/data/val.bin"
    train_mm = np.memmap(pretrain_bin, dtype=np.uint16, mode="r") if pretrain_bin.is_file() else None
    val_mm = np.memmap(val_bin, dtype=np.uint16, mode="r") if val_bin.is_file() else None
    if train_mm is not None and args.mode in ("train", "fim-rl") and device.type == "cuda":
        try:
            avail_kb = int(
                next((ln.split()[1] for ln in Path("/proc/meminfo").read_text().splitlines() if ln.startswith("MemAvailable:")), "0")
            )
            if avail_kb >= 20 * 1024 * 1024:
                train_mm._mmap.madvise(mmap.MADV_WILLNEED)
                _ = int(train_mm[::2048].astype(np.uint64).sum())
                print(f"[HOST-RAM] Pre-warmed {pretrain_bin.stat().st_size / (1024**3):.2f} GiB pretrain shard into DDR4 page cache.", flush=True)
        except Exception:
            pass

    model = ModernTransformerLM(mcfg).to(device=device, dtype=torch.bfloat16 if device.type == "cuda" else torch.float32)

    init_path = args.checkpoint
    if init_path is None and spec.get("init_from"):
        cand = REPO_ROOT / spec["init_from"]
        if cand.is_file():
            init_path = cand

    start_step = 0
    best_loss = 999.0
    resume_opt_sd: dict[str, Any] | None = None
    latest_pt = ckpt_dir / "latest.pt"
    prev_pt = ckpt_dir / "latest.pt.prev"
    resume_src: Path | None = None
    for cand_pt in (latest_pt, prev_pt):
        if cand_pt.is_file():
            try:
                ckpt = torch.load(cand_pt, map_location="cpu", weights_only=False)
                model.load_state_dict({k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()})
                start_step = int(ckpt.get("step", 0))
                # Only inherit best_loss when checkpoint came from real val eval tracking
                best_loss = float(ckpt.get("best_val_loss", 999.0)) if ckpt.get("last_val_loss") is not None else 999.0
                resume_opt_sd = ckpt.get("optimizer_state_dict")
                if isinstance(ckpt.get("rng_state"), dict):
                    rng_d = ckpt["rng_state"]
                    if "torch" in rng_d:
                        torch.set_rng_state(rng_d["torch"])
                    if "numpy" in rng_d:
                        np.random.set_state(rng_d["numpy"])
                resume_src = cand_pt
                break
            except Exception as exc:
                print(f"[WARN] Could not load {cand_pt}: {exc}", flush=True)

    if resume_src is not None:
        print(f"Resumed {spec['id']} from {resume_src} (step={start_step}, opt_state={'yes' if resume_opt_sd else 'warmup'})", flush=True)
    elif init_path is not None and init_path.is_file():
        ckpt = torch.load(init_path, map_location="cpu", weights_only=False)
        model.load_state_dict({k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()})
        print(f"Initialized {spec['id']} first-party trunk from {init_path}", flush=True)

    if use_fsdp and world_size >= 2:
        from torch.distributed.fsdp import FullyShardedDataParallel as FSDP
        model = FSDP(model)
    elif device.type == "cuda" and not args.no_compile and hasattr(torch, "compile"):
        raw_m = model
        try:
            for i in range(len(raw_m.blocks)):
                raw_m.blocks[i] = torch.compile(raw_m.blocks[i], dynamic=True)
            print("[ADAPTIVE-GPU] Per-block dynamic torch.compile(dynamic=True) active.", flush=True)
        except Exception as exc:
            print(f"[WARN] torch.compile skipped ({exc}); using eager BF16.", flush=True)

    if offload:
        optimizer: Any = CPUOffloadedAdamW(list(model.parameters()), lr=args.lr)
    else:
        decay_params = [p for p in model.parameters() if p.dim() >= 2]
        nodecay_params = [p for p in model.parameters() if p.dim() < 2]
        optimizer = torch.optim.AdamW(
            [{"params": decay_params, "weight_decay": 0.1}, {"params": nodecay_params, "weight_decay": 0.0}],
            lr=args.lr,
            betas=(0.9, 0.95),
            fused=(device.type == "cuda"),
        )
    if resume_opt_sd is not None:
        try:
            optimizer.load_state_dict(resume_opt_sd)
        except Exception as exc:
            print(f"[WARN] Optimizer state skipped on resume ({exc}); warming up cleanly.", flush=True)

    receipt = enforce_first_party_provenance(
        stage=f"coder_rung_{spec['rung'].lower()}",
        model_name=spec["name"],
        datasets=["opencodeinstruct", "smoltalk", "oasst2", "frozen_commercial"],
        init_from=init_path,
    )
    write_provenance_artifacts(ckpt_dir, receipt)

    total_steps = args.steps if args.steps > 0 else int(plan.get("default_steps", 1500))
    init_mb = max(1, int(plan.get("micro_batch", 1)))
    init_accum = max(1, int(plan.get("grad_accum", 16)))

    tuner = GPUReceptiveTuner(
        device=device,
        initial_mb=init_mb,
        initial_accum=init_accum,
        ctx_len=mcfg.context_len,
        offload_cpu=offload,
        model=model if not hasattr(model, "module") else model.module,
        max_mb=(4 if offload else (8 if exact_params >= 450_000_000 else 10)),
        target_vram_hi=(0.91 if offload else 0.95),
    )
    curriculum = AdaptiveCurriculumScheduler(
        base_lr=args.lr,
        total_steps=total_steps,
        base_seqs=init_mb * init_accum,
    )

    print(
        f"[ENGINE-READY] packed_code_blocks={pack_x.size(0)}x{mcfg.context_len} | "
        f"init_mb={tuner.mb} accum={tuner.accum} | grad_ckpt={mcfg.use_grad_checkpoint} | "
        f"verifiable_tasks={len(UNIT_TEST_TASKS)}",
        flush=True,
    )

    stop_requested = False

    def _on_signal(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        if not stop_requested:
            print(f"\n[SIGNAL {signum}] Completing active step & saving atomic checkpoint...", flush=True)
        stop_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    enc = tiktoken.get_encoding("gpt2")
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats(device)

    model.train()
    last_gnorm = 0.6
    latest_val_loss: float | None = None
    tokens_seen = 0

    for step in range(start_step + 1, total_steps + 1):
        t_step = time.perf_counter()
        cur_lr = curriculum.compute_lr(step, start_step, tuner.mb * tuner.accum, last_gnorm)
        for pg in optimizer.param_groups:
            pg["lr"] = cur_lr

        # Retry cleanly if scaling micro_batch ever triggers a CUDA OOM boundary
        while True:
            if isinstance(optimizer, CPUOffloadedAdamW):
                optimizer.zero_grad()
            else:
                optimizer.zero_grad(set_to_none=True)
            step_loss = 0.0
            stream_losses: dict[str, list[float]] = {"pretrain": [], "code_fim": []}
            step_accum = tuner.accum
            step_mb = tuner.mb
            try:
                for a_idx in range(step_accum):
                    stream = curriculum.choose_stream(train_mm is not None and spec["init_mode"] == "scratch", step, a_idx)
                    batch_block_ids: list[int] = []
                    if stream == "code_fim" and curriculum.self_taught_pool and (a_idx % 5 == 0):
                        # Pack verified self-taught snippets to full ctx_len blocks and backfill remaining rows
                        replay_ex = random.choices(curriculum.self_taught_pool, k=max(step_mb * 6, 12))
                        px_s, py_s = _pack_examples_to_blocks(
                            replay_ex, mcfg.context_len, pad_token=enc.eot_token, allow_empty=True
                        )
                        n_packed = min(step_mb, int(px_s.size(0)))
                        if n_packed >= step_mb:
                            xb = px_s[:step_mb].to(torch.long).to(device)
                            yb = py_s[:step_mb].to(torch.long).to(device)
                        else:
                            fb_x, fb_y, batch_block_ids = _sample_packed_code_batch(
                                pack_x, pack_y, step_mb - n_packed, device, hard_pool=curriculum.hard_code_pool
                            )
                            if n_packed > 0:
                                xb = torch.cat([px_s[:n_packed].to(torch.long).to(device), fb_x], dim=0)
                                yb = torch.cat([py_s[:n_packed].to(torch.long).to(device), fb_y], dim=0)
                            else:
                                xb, yb = fb_x, fb_y
                    elif stream == "code_fim":
                        xb, yb, batch_block_ids = _sample_packed_code_batch(
                            pack_x, pack_y, step_mb, device, hard_pool=curriculum.hard_code_pool
                        )
                    else:
                        assert train_mm is not None
                        xb, yb = _sample_memmap_batch(train_mm, mcfg.context_len, step_mb, device)
                    with torch.amp.autocast("cuda", dtype=torch.bfloat16) if device.type == "cuda" else nullcontext():
                        _, loss, _ = model(xb, yb, ce_chunk_size=1024)
                    assert loss is not None
                    (loss / step_accum).backward()
                    lval = float(loss.item())
                    step_loss += lval / step_accum
                    stream_losses[stream].append(lval)
                    if batch_block_ids:
                        curriculum.update_hard_blocks(batch_block_ids, lval)
                break
            except torch.cuda.OutOfMemoryError:
                if not tuner.handle_oom():
                    raise

        for sname, svals in stream_losses.items():
            if svals:
                curriculum.update(sname, sum(svals) / len(svals), last_gnorm)

        mean_reward = 0.0
        run_rl_now = (args.mode == "fim-rl") or (step % curriculum.rl_every == 0 and spec["id"] != "symon-coder-a")
        if run_rl_now:
            _, mean_reward, rl_applied = _run_rl_step(
                model if not hasattr(model, "module") else model.module,
                enc,
                device,
                ctx_limit=mcfg.context_len,
                self_taught_pool=curriculum.self_taught_pool,
                curriculum=curriculum,
                loss_weight=0.25,
            )
            if rl_applied:
                curriculum.rl_nonzero_hits += 1
            if mean_reward > 0:
                curriculum.rl_passes += 1

        if isinstance(optimizer, CPUOffloadedAdamW):
            gnorm = optimizer.step()
        else:
            gnorm = float(torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0).item())
            optimizer.step()
        last_gnorm = gnorm

        if device.type == "cuda":
            torch.cuda.synchronize(device)
        dt = time.perf_counter() - t_step
        step_tokens = step_mb * step_accum * mcfg.context_len
        tokens_seen += step_tokens
        tok_per_sec = step_tokens / max(dt, 1e-6)

        curriculum.update("pretrain" if train_mm is not None else "code_fim", step_loss, gnorm)
        curriculum.step_adaptation(step, step_loss)
        if not args.no_adapt and step >= start_step + 4 and (step % 8 == 0):
            tuner.adapt(step, tok_per_sec)

        if step == start_step + 1 or step % 5 == 0 or step == total_steps or stop_requested:
            vram_alloc_gb = torch.cuda.max_memory_allocated(device) / (1024**3) if device.type == "cuda" else 0.0
            vram_res_gb = torch.cuda.max_memory_reserved(device) / (1024**3) if device.type == "cuda" else 0.0
            vram_str = f"{vram_alloc_gb:.2f}/{vram_res_gb:.2f} GB" if vram_res_gb > 0 else f"{vram_alloc_gb:.2f} GB"
            print(
                f"step {step:5d}/{total_steps} | loss {step_loss:.4f} | lr {cur_lr:.2e} | reward {mean_reward:+.2f} | "
                f"gnorm {gnorm:.2f} | {tok_per_sec:,.0f} tok/s | VRAM {vram_str} | {dt:.1f}s/step | "
                f"mb={step_mb} accum={step_accum} gc={int(mcfg.use_grad_checkpoint)} code={int(round(curriculum.code_ratio*100))}% hard={len(curriculum.hard_code_pool)}",
                flush=True,
            )

        eff_save_every = min(args.save_every, 40) if exact_params >= 2_000_000_000 else args.save_every
        eff_val_every = min(100, eff_save_every) if exact_params >= 2_000_000_000 else 100
        if val_mm is not None and (step % eff_val_every == 0 or step == total_steps):
            val_loss = _evaluate_val_loss(model, val_mm, mcfg.context_len, device, batches=4)
            if val_loss is not None:
                latest_val_loss = val_loss
                ppl = math.exp(min(20.0, val_loss))
                print(
                    f"[EVAL step {step}] val_loss {val_loss:.4f} (ppl {ppl:.1f}) | tokens_seen {tokens_seen / 1e6:.2f}M",
                    flush=True,
                )
                if val_loss < best_loss:
                    best_loss = val_loss
        elif val_mm is None and step_loss < best_loss:
            best_loss = step_loss

        if step % eff_save_every == 0 or step == total_steps or stop_requested:
            _save_rung_checkpoint(
                ckpt_dir=ckpt_dir,
                model=model,
                optimizer=optimizer,
                mcfg=mcfg,
                spec=spec,
                step=step,
                best_loss=best_loss,
                tuner=tuner,
                curriculum=curriculum,
                val_loss=latest_val_loss,
            )

        if stop_requested:
            print(f"[SAFE STOP] Checkpoint flushed cleanly at step {step}/{total_steps}.", flush=True)
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
