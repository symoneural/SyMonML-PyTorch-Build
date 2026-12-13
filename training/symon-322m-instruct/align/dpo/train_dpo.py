#!/usr/bin/env python3
"""
symon-322m-instruct/align/dpo/train_dpo.py — First-Party Direct Preference Optimization
========================================================================================
Aligns a Symon 322M SFT checkpoint with pure PyTorch DPO using verified commercially
clear preference sources:
  - local_interactions (align/sessions/interactions.jsonl chosen/rejected pairs)
  - helpsteer2         (nvidia/HelpSteer2, CC-BY-4.0)
  - oasst2             (OpenAssistant/oasst2 human-ranked assistant sibling replies, Apache-2.0)

Zero third-party base weights, zero AGPL libraries, and zero GPT-4 distillation data.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

_ENGINE_DIR = str(Path(__file__).resolve().parents[4] / "engine" / "training" / "transformer_torch")
if _ENGINE_DIR not in sys.path:
    sys.path.insert(0, _ENGINE_DIR)

import numpy as np
import tiktoken
import torch
import torch.nn.functional as F

from chunked_loss import chunked_seq_logps
from config_322m import ModelConfig
from provenance import enforce_first_party_provenance, write_provenance_artifacts
from transformer_322m import ModernTransformerLM


def _encode_preference_pair(
    prompt: str,
    chosen: str,
    rejected: str,
    enc: tiktoken.Encoding,
    max_len: int,
) -> tuple[list[int], list[int], list[int], list[int]] | None:
    """Encode (prompt + chosen, chosen_mask_y, prompt + rejected, rejected_mask_y)."""
    p_text = f"User: {prompt.strip()}\nAssistant:"
    p_ids = enc.encode_ordinary(p_text)
    if len(p_ids) >= max_len - 16:
        p_ids = p_ids[-(max_len // 2) :]

    c_ids = enc.encode_ordinary(" " + chosen.strip()) + [enc.eot_token]
    r_ids = enc.encode_ordinary(" " + rejected.strip()) + [enc.eot_token]
    if len(c_ids) < 2 or len(r_ids) < 2:
        return None

    def _build(resp_ids: list[int]) -> tuple[list[int], list[int]]:
        toks = (p_ids + resp_ids)[: max_len + 1]
        mask = ([False] * len(p_ids) + [True] * len(resp_ids))[: max_len + 1]
        x = toks[:-1]
        y_raw = toks[1:]
        y_m = mask[1:]
        y = [tid if keep else -100 for tid, keep in zip(y_raw, y_m)]
        return x, y

    cx, cy = _build(c_ids)
    rx, ry = _build(r_ids)
    if len(cx) < 8 or len(rx) < 8:
        return None
    if not any(t != -100 for t in cy) or not any(t != -100 for t in ry):
        return None
    return cx, cy, rx, ry


def _load_local_preference_pairs(jsonl_path: Path) -> list[tuple[str, str, str]]:
    """Read local preference pairs (prompt, chosen, rejected) from interactions.jsonl."""
    out: list[tuple[str, str, str]] = []
    if not jsonl_path.is_file():
        return out
    for raw in jsonl_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        prompt = str(obj.get("prompt") or obj.get("user") or "").strip()
        chosen = str(obj.get("chosen") or obj.get("corrected") or obj.get("reply") or "").strip()
        rejected = str(obj.get("rejected") or obj.get("original_reply") or obj.get("bad_reply") or "").strip()
        if prompt and chosen and rejected and chosen != rejected:
            out.append((prompt, chosen, rejected))
    return out


def _collect_helpsteer2_pairs(max_pairs: int) -> list[tuple[str, str, str]]:
    """Stream nvidia/HelpSteer2 (CC-BY-4.0) and pair best vs worst scored responses per prompt."""
    from datasets import load_dataset

    ds = load_dataset("nvidia/HelpSteer2", split="train", streaming=True)
    grouped: dict[str, list[tuple[float, str]]] = defaultdict(list)
    pairs: list[tuple[str, str, str]] = []
    seen_prompts: set[str] = set()

    for idx, row in enumerate(ds):
        prompt = str(row.get("prompt") or "").strip()
        resp = str(row.get("response") or "").strip()
        if not prompt or not resp:
            continue
        score = (
            float(row.get("helpfulness") or 0.0)
            + float(row.get("correctness") or 0.0)
            + 0.5 * float(row.get("coherence") or 0.0)
        )
        grouped[prompt].append((score, resp))
        if len(grouped[prompt]) >= 2 and prompt not in seen_prompts:
            items = sorted(grouped[prompt], key=lambda t: t[0])
            worst_s, worst_r = items[0]
            best_s, best_r = items[-1]
            if best_s - worst_s >= 1.0 and best_r != worst_r:
                pairs.append((prompt, best_r, worst_r))
                seen_prompts.add(prompt)
        if len(pairs) >= max_pairs or idx >= max_pairs * 8:
            break
    return pairs


def _collect_oasst2_pairs(max_pairs: int) -> list[tuple[str, str, str]]:
    """Stream OpenAssistant/oasst2 (Apache-2.0) and pair ranked English assistant siblings."""
    from datasets import load_dataset

    ds = load_dataset("OpenAssistant/oasst2", split="train", streaming=True)
    messages: dict[str, dict] = {}
    children_by_parent: dict[str, list[dict]] = defaultdict(list)

    for idx, row in enumerate(ds):
        if row.get("deleted"):
            continue
        lang = str(row.get("lang") or "en").lower()
        if not lang.startswith("en"):
            continue
        mid = str(row.get("message_id") or "")
        text = str(row.get("text") or "").strip()
        role = str(row.get("role") or "").strip().lower()
        parent_id = row.get("parent_id")
        if not mid or not text:
            continue
        messages[mid] = {"role": role, "text": text, "parent_id": str(parent_id) if parent_id else None}
        if role == "assistant" and parent_id and row.get("rank") is not None:
            children_by_parent[str(parent_id)].append({"rank": int(row["rank"]), "text": text})
        if idx >= max_pairs * 25:
            break

    pairs: list[tuple[str, str, str]] = []
    for pid, replies in children_by_parent.items():
        parent = messages.get(pid)
        if not parent or parent["role"] != "prompter" or len(replies) < 2:
            continue
        ranked = sorted(replies, key=lambda r: r["rank"])
        if ranked[0]["rank"] < ranked[-1]["rank"] and ranked[0]["text"] != ranked[-1]["text"]:
            pairs.append((parent["text"], ranked[0]["text"], ranked[-1]["text"]))
        if len(pairs) >= max_pairs:
            break
    return pairs


def prepare_dpo_dataset(
    cache_path: Path,
    enc: tiktoken.Encoding,
    max_len: int,
    max_examples: int,
    local_jsonl: Path,
    datasets_spec: str,
) -> tuple[list[tuple[list[int], list[int], list[int], list[int]]], list[tuple[list[int], list[int], list[int], list[int]]]]:
    """Build or load tokenized DPO preference tuples."""
    if cache_path.is_file():
        cached = torch.load(cache_path, map_location="cpu", weights_only=False)
        if cached.get("max_len") == max_len and len(cached.get("train", [])) >= max(32, int(max_examples * 0.5)):
            print(f"Loaded cached DPO dataset: {cache_path} (train={len(cached['train']):,}, val={len(cached['val']):,})")
            return cached["train"], cached["val"]

    print(f"Preparing DPO dataset (target={max_examples:,} pairs, max_len={max_len}, sources={datasets_spec})...")
    raw_pairs: list[tuple[str, str, str]] = []

    local_pairs = _load_local_preference_pairs(local_jsonl)
    if local_pairs:
        for _ in range(4):
            raw_pairs.extend(local_pairs)
        print(f"  Added {len(local_pairs)} local preference pairs (4x weight)")

    sources = [s.strip().lower() for s in datasets_spec.split(",") if s.strip()]
    per_src = max(100, max_examples // max(1, len(sources)))
    for src in sources:
        if src == "local_interactions":
            continue
        try:
            if src == "helpsteer2":
                got = _collect_helpsteer2_pairs(per_src)
            elif src == "oasst2":
                got = _collect_oasst2_pairs(per_src)
            else:
                got = []
            raw_pairs.extend(got)
            print(f"  Collected {len(got):,} preference pairs from '{src}'")
        except Exception as exc:
            print(f"  [warn] DPO source '{src}' failed ({exc}); continuing.")

    encoded: list[tuple[list[int], list[int], list[int], list[int]]] = []
    for p, ch, rj in raw_pairs:
        item = _encode_preference_pair(p, ch, rj, enc, max_len)
        if item is not None:
            encoded.append(item)
        if len(encoded) >= max_examples:
            break

    if len(encoded) < 16:
        raise RuntimeError(f"Only collected {len(encoded)} DPO pairs; check dataset sources.")

    rng = random.Random(42)
    rng.shuffle(encoded)
    val_n = min(max(8, len(encoded) // 10), 256)
    val_pairs = encoded[:val_n]
    train_pairs = encoded[val_n:]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"max_len": max_len, "train": train_pairs, "val": val_pairs}, cache_path)
    print(f"Cached DPO dataset -> {cache_path} (train={len(train_pairs):,}, val={len(val_pairs):,})")
    return train_pairs, val_pairs


def make_dpo_batch(
    pairs: list[tuple[list[int], list[int], list[int], list[int]]],
    batch_size: int,
    pad_id: int,
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    chosen = [pairs[random.randrange(len(pairs))] for _ in range(batch_size)]
    max_seq = max(max(len(cx), len(rx)) for cx, _, rx, _ in chosen)
    max_seq = ((max_seq + 7) // 8) * 8

    cx_arr = np.full((batch_size, max_seq), pad_id, dtype=np.int64)
    cy_arr = np.full((batch_size, max_seq), -100, dtype=np.int64)
    rx_arr = np.full((batch_size, max_seq), pad_id, dtype=np.int64)
    ry_arr = np.full((batch_size, max_seq), -100, dtype=np.int64)
    for i, (cx, cy, rx, ry) in enumerate(chosen):
        cx_arr[i, : len(cx)] = cx
        cy_arr[i, : len(cy)] = cy
        rx_arr[i, : len(rx)] = rx
        ry_arr[i, : len(ry)] = ry

    return (
        torch.from_numpy(cx_arr).to(device, non_blocking=True),
        torch.from_numpy(cy_arr).to(device, non_blocking=True),
        torch.from_numpy(rx_arr).to(device, non_blocking=True),
        torch.from_numpy(ry_arr).to(device, non_blocking=True),
    )


def seq_logps(model: ModernTransformerLM, xb: torch.Tensor, yb: torch.Tensor) -> torch.Tensor:
    """Sum of log probabilities strictly across non-masked (-100) response tokens (VRAM-safe)."""
    with torch.amp.autocast(device_type=xb.device.type, dtype=torch.bfloat16):
        return chunked_seq_logps(model, xb, yb, chunk_size=1024)


def dpo_step_loss(
    policy: ModernTransformerLM,
    ref_model: ModernTransformerLM,
    cx: torch.Tensor,
    cy: torch.Tensor,
    rx: torch.Tensor,
    ry: torch.Tensor,
    beta: float,
) -> tuple[torch.Tensor, float, float]:
    pi_c = seq_logps(policy, cx, cy)
    pi_r = seq_logps(policy, rx, ry)
    with torch.no_grad():
        ref_c = seq_logps(ref_model, cx, cy)
        ref_r = seq_logps(ref_model, rx, ry)
    chosen_rewards = beta * (pi_c - ref_c)
    rejected_rewards = beta * (pi_r - ref_r)
    margin = chosen_rewards - rejected_rewards
    loss = -F.logsigmoid(beta * ((pi_c - pi_r) - (ref_c - ref_r))).mean()
    acc = float((margin > 0).float().mean().item())
    return loss, float(margin.mean().item()), acc


@torch.no_grad()
def evaluate_dpo(
    policy: ModernTransformerLM,
    ref_model: ModernTransformerLM,
    val_pairs: list[tuple[list[int], list[int], list[int], list[int]]],
    micro_batch: int,
    pad_id: int,
    device: torch.device,
    beta: float,
    eval_iters: int = 12,
) -> tuple[float, float, float]:
    policy.eval()
    losses, margins, accs = [], [], []
    for _ in range(eval_iters):
        cx, cy, rx, ry = make_dpo_batch(val_pairs, micro_batch, pad_id, device)
        loss, margin, acc = dpo_step_loss(policy, ref_model, cx, cy, rx, ry, beta)
        losses.append(float(loss.item()))
        margins.append(margin)
        accs.append(acc)
    policy.train()
    n = max(1, len(losses))
    return sum(losses) / n, sum(margins) / n, sum(accs) / n


def save_dpo_checkpoints(
    ckpt_dir: Path,
    policy: ModernTransformerLM,
    optimizer: torch.optim.Optimizer,
    mcfg: ModelConfig,
    step: int,
    best_acc: float,
    best_margin: float,
    is_best: bool,
) -> None:
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    clean_sd = policy.clean_state_dict()
    latest = ckpt_dir / "latest.pt"
    prev = ckpt_dir / "latest.pt.prev"
    tmp_latest = ckpt_dir / "latest.pt.tmp"
    torch.save(
        {
            "model_state_dict": clean_sd,
            "optimizer_state_dict": optimizer.state_dict(),
            "model_config": mcfg.to_dict(),
            "step": step,
            "best_val_acc": best_acc,
            "best_val_margin": best_margin,
            "tokenizer": "gpt2",
            "stage": "dpo_322m",
        },
        tmp_latest,
    )
    if latest.exists():
        try:
            latest.replace(prev)
        except Exception:
            pass
    tmp_latest.replace(latest)

    if is_best:
        bf16_sd = {k: v.detach().to(torch.bfloat16).cpu() for k, v in clean_sd.items()}
        tmp_best = ckpt_dir / "best.pt.tmp"
        torch.save(
            {
                "model_state_dict": bf16_sd,
                "model_config": mcfg.to_dict(),
                "step": step,
                "val_acc": best_acc,
                "val_margin": best_margin,
                "tokenizer": "gpt2",
                "dtype": "bfloat16",
                "stage": "dpo_322m",
            },
            tmp_best,
        )
        tmp_best.replace(ckpt_dir / "best.pt")


def get_lr(step: int, max_steps: int, warmup: int, max_lr: float, min_lr: float) -> float:
    w = min(warmup, max(1, max_steps // 10))
    if step <= w:
        return max_lr * (step / w)
    prog = (step - w) / max(1, max_steps - w)
    return min_lr + 0.5 * (max_lr - min_lr) * (1.0 + math.cos(math.pi * prog))


def main() -> None:
    dpo_dir = Path(__file__).resolve().parent
    model_dir = dpo_dir.parents[1]
    default_init = model_dir / "sft/checkpoints/best.pt"

    p = argparse.ArgumentParser(description="First-Party Direct Preference Optimization (DPO)")
    p.add_argument("--init-from", type=Path, default=default_init)
    p.add_argument("--checkpoint-dir", type=Path, default=dpo_dir / "checkpoints")
    p.add_argument("--cache-path", type=Path, default=dpo_dir / "data/dpo_cache.pt")
    p.add_argument("--datasets", type=str, default="helpsteer2,oasst2")
    p.add_argument("--model-name", type=str, default="Symon-322M-DPO")
    p.add_argument("--max-examples", type=int, default=12000)
    p.add_argument("--max-seq-len", type=int, default=1024)
    p.add_argument("--max-steps", type=int, default=600)
    p.add_argument("--micro-batch", type=int, default=2)
    p.add_argument("--grad-accum", type=int, default=8)
    p.add_argument("--beta", type=float, default=0.1)
    p.add_argument("--max-lr", type=float, default=5e-6)
    p.add_argument("--min-lr", type=float, default=5e-7)
    p.add_argument("--warmup-steps", type=int, default=40)
    p.add_argument("--eval-every", type=int, default=50)
    p.add_argument("--save-every", type=int, default=100)
    p.add_argument("--max-wall-sec", type=int, default=0)
    p.add_argument("--grad-ckpt", action="store_true")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--allow-noncommercial", action="store_true")
    p.add_argument("--prepare-only", action="store_true", help="Pre-build DPO preference cache on CPU without GPU training")
    args = p.parse_args()

    ds_list = [s.strip() for s in args.datasets.split(",") if s.strip()]
    prov_receipt = enforce_first_party_provenance(
        stage="dpo_322m",
        model_name=args.model_name,
        datasets=ds_list,
        init_from=None if args.prepare_only else args.init_from,
        allow_noncommercial=args.allow_noncommercial,
    )
    if args.prepare_only:
        enc = tiktoken.get_encoding("gpt2")
        train_pairs, val_pairs = prepare_dpo_dataset(
            cache_path=args.cache_path,
            enc=enc,
            max_len=args.max_seq_len,
            max_examples=args.max_examples,
            local_jsonl=model_dir / "align/sessions/interactions.jsonl",
            datasets_spec=args.datasets,
        )
        print(f"Prepared DPO cache cleanly: train={len(train_pairs):,}, val={len(val_pairs):,} -> {args.cache_path}")
        return
    write_provenance_artifacts(args.checkpoint_dir, prov_receipt)

    assert torch.cuda.is_available(), "CUDA GPU is required for DPO training!"
    device = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    enc = tiktoken.get_encoding("gpt2")

    if not args.init_from.is_file():
        raise FileNotFoundError(f"SFT checkpoint not found for DPO reference: {args.init_from}")

    ref_ckpt = torch.load(args.init_from, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ref_ckpt["model_config"])
    mcfg.use_grad_checkpoint = args.grad_ckpt
    ref_sd = {k.replace("._orig_mod.", "."): v for k, v in ref_ckpt["model_state_dict"].items()}

    latest_path = args.checkpoint_dir / "latest.pt"
    start_step = 0
    best_acc = -1.0
    best_margin = float("-inf")
    resume_opt = None
    if args.resume and latest_path.is_file():
        print(f"Resuming DPO policy from {latest_path} (reference remains {args.init_from})...")
        pol_ckpt = torch.load(latest_path, map_location="cpu", weights_only=False)
        start_step = int(pol_ckpt.get("step", 0))
        best_acc = float(pol_ckpt.get("best_val_acc", -1.0))
        best_margin = float(pol_ckpt.get("best_val_margin", float("-inf")))
        resume_opt = pol_ckpt.get("optimizer_state_dict")
        pol_sd = {k.replace("._orig_mod.", "."): v for k, v in pol_ckpt["model_state_dict"].items()}
    else:
        print(f"Initializing DPO policy & frozen BF16 reference from {args.init_from}...")
        pol_sd = ref_sd

    seq_cap = min(mcfg.context_len, max(128, args.max_seq_len))
    train_pairs, val_pairs = prepare_dpo_dataset(
        cache_path=args.cache_path,
        enc=enc,
        max_len=seq_cap,
        max_examples=args.max_examples,
        local_jsonl=model_dir / "align/sessions/interactions.jsonl",
        datasets_spec=args.datasets,
    )

    ref_cfg = ModelConfig.from_dict(ref_ckpt["model_config"])
    ref_cfg.use_grad_checkpoint = False
    ref_model = ModernTransformerLM(ref_cfg).to(device=device, dtype=torch.bfloat16)
    ref_model.load_state_dict(ref_sd)
    ref_model.eval()
    for p_ref in ref_model.parameters():
        p_ref.requires_grad_(False)
    del ref_sd

    policy = ModernTransformerLM(mcfg).to(device=device)
    policy.load_state_dict(pol_sd)
    del pol_sd

    decay = [p_t for p_t in policy.parameters() if p_t.dim() >= 2]
    nodecay = [p_t for p_t in policy.parameters() if p_t.dim() < 2]
    optimizer = torch.optim.AdamW(
        [{"params": decay, "weight_decay": 0.01}, {"params": nodecay, "weight_decay": 0.0}],
        lr=args.max_lr,
        betas=(0.9, 0.95),
        fused=True,
    )
    if resume_opt is not None:
        optimizer.load_state_dict(resume_opt)
        del resume_opt

    print("=" * 76)
    print(f"SYMONTRAINING — {args.model_name.upper()} DPO ALIGNMENT (beta={args.beta})")
    print("=" * 76)
    print(f"Provenance : {prov_receipt['license_name']} | commercial={prov_receipt['commercial_use_cleared']}")
    print(f"Batching   : micro={args.micro_batch} x accum={args.grad_accum} | seq_cap={seq_cap} | steps {start_step}->{args.max_steps}")
    print("-" * 76)

    torch.cuda.reset_peak_memory_stats()
    step = start_step
    wall_t0 = time.monotonic()
    try:
        for step in range(start_step + 1, args.max_steps + 1):
            t0 = time.perf_counter()
            lr = get_lr(step, args.max_steps, args.warmup_steps, args.max_lr, args.min_lr)
            for pg in optimizer.param_groups:
                pg["lr"] = lr

            optimizer.zero_grad(set_to_none=True)
            accum_loss = 0.0
            accum_margin = 0.0
            accum_acc = 0.0
            for _ in range(args.grad_accum):
                cx, cy, rx, ry = make_dpo_batch(train_pairs, args.micro_batch, enc.eot_token, device)
                loss, margin, acc = dpo_step_loss(policy, ref_model, cx, cy, rx, ry, args.beta)
                (loss / args.grad_accum).backward()
                accum_loss += float(loss.item()) / args.grad_accum
                accum_margin += margin / args.grad_accum
                accum_acc += acc / args.grad_accum

            gnorm = float(torch.nn.utils.clip_grad_norm_(policy.parameters(), 1.0))
            optimizer.step()
            torch.cuda.synchronize()
            dt = max(time.perf_counter() - t0, 1e-6)
            peak_gb = torch.cuda.max_memory_allocated() / (1024**3)
            reserved_gb = torch.cuda.max_memory_reserved() / (1024**3)

            if step == start_step + 1 or step % 5 == 0 or step == args.max_steps:
                eta_min = ((args.max_steps - step) * dt) / 60.0
                print(
                    f"step {step:4d}/{args.max_steps} | loss {accum_loss:.3f} | margin {accum_margin:+.3f} | "
                    f"acc {accum_acc*100:.1f}% | lr {lr:.2e} | gnorm {gnorm:.2f} | VRAM {peak_gb:.2f}/{reserved_gb:.2f} GB | ETA {eta_min:.1f}m",
                    flush=True,
                )

            if step % args.eval_every == 0 or step == args.max_steps:
                v_loss, v_margin, v_acc = evaluate_dpo(policy, ref_model, val_pairs, args.micro_batch, enc.eot_token, device, args.beta)
                is_best = (v_acc > best_acc) or (abs(v_acc - best_acc) < 1e-6 and v_margin > best_margin)
                if is_best:
                    best_acc = v_acc
                    best_margin = v_margin
                save_dpo_checkpoints(args.checkpoint_dir, policy, optimizer, mcfg, step, best_acc, best_margin, is_best)
                tag = "  <-- NEW BEST (saved best.pt)" if is_best else ""
                print(
                    f"  [EVAL step {step:4d}] val_loss {v_loss:.4f} | val_margin {v_margin:+.3f} | val_acc {v_acc*100:.1f}%{tag}",
                    flush=True,
                )
            elif step % args.save_every == 0:
                save_dpo_checkpoints(args.checkpoint_dir, policy, optimizer, mcfg, step, best_acc, best_margin, False)
                print(f"  [CKPT] Saved resumable DPO state -> {latest_path}", flush=True)

            if args.max_wall_sec > 0 and (time.monotonic() - wall_t0) >= args.max_wall_sec:
                print(f"[WALL BUDGET] Saving DPO checkpoint at step {step}...", flush=True)
                save_dpo_checkpoints(args.checkpoint_dir, policy, optimizer, mcfg, step, best_acc, best_margin, False)
                break
    except KeyboardInterrupt:
        print(f"\n[Ctrl+C] Saving safe resumable DPO checkpoint at step {step}...", flush=True)
        save_dpo_checkpoints(args.checkpoint_dir, policy, optimizer, mcfg, step, best_acc, best_margin, False)

    summary = {
        "stage": "dpo_322m",
        "model_name": args.model_name,
        "final_step": step,
        "best_val_acc": round(best_acc, 4) if best_acc >= 0 else None,
        "best_val_margin": round(best_margin, 4) if math.isfinite(best_margin) else None,
        "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / (1024**3), 2),
        "reserved_gb": round(torch.cuda.max_memory_reserved() / (1024**3), 2),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    args.checkpoint_dir.mkdir(parents=True, exist_ok=True)
    (args.checkpoint_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nDPO finished! Summary:", json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
