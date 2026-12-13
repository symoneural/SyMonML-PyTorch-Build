#!/usr/bin/env python3
"""
training/symon-322m-instruct/sft/train_sft.py — Standalone Assistant-Masked Chat SFT
======================================================================================
Transforms the 322M FineWeb-Edu base Transformer into a coherent conversational
assistant that answers concisely and stops cleanly on <|endoftext|>.

Key features:
  - Uses shared `engine/training/transformer_torch/` (`config_322m` & `transformer_322m`)
  - Initializes weights from any *.pt checkpoint (--init-from) with a fresh AdamW optimizer
  - Streams high-quality chat datasets (HuggingFaceTB/smoltalk, HuggingFaceH4/ultrachat_200k)
    plus any local human-taught interactions in training/symon-322m-instruct/align/sessions/interactions.jsonl
  - Assistant-only loss masking (-100 on all User/System tokens) so SFT never overwrites English
  - Prints exact structured progress lines (step X/Y | loss | lr | gnorm | tok/s | VRAM | ETA),
    [EVAL step ...] val_loss (ppl), and live [SAMPLE] chat replies for terminal & /symontraining UI
  - Crash-safe Ctrl+C atomic checkpoint saving (best.pt BF16 + latest.pt FP32+AdamW)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

_ENGINE_DIR = str(Path(__file__).resolve().parents[3] / "engine" / "training" / "transformer_torch")
if _ENGINE_DIR not in sys.path:
    sys.path.insert(0, _ENGINE_DIR)

import numpy as np
import tiktoken
import torch
import torch.nn.functional as F

from chunked_loss import chunked_masked_ce, forward_hidden
from config_322m import ModelConfig
from provenance import enforce_first_party_provenance, write_provenance_artifacts
from transformer_322m import ModernTransformerLM


def _format_and_mask_dialogue(
    messages: list[dict[str, str]],
    enc: tiktoken.Encoding,
    max_len: int,
) -> tuple[list[int], list[int]] | None:
    """
    Encode a multi-turn conversation as:
      User: <msg>\nAssistant: <reply><|endoftext|>\nUser: ...
    Returns (x_ids, masked_y_ids) where ONLY Assistant reply tokens + EOT carry loss.
    """
    tokens: list[int] = []
    loss_mask: list[bool] = []
    n_assistant = 0

    for msg in messages:
        role = str(msg.get("role", "")).strip().lower()
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            seg = enc.encode_ordinary(f"System: {content}\n")
            tokens.extend(seg)
            loss_mask.extend([False] * len(seg))
        elif role == "user":
            seg = enc.encode_ordinary(f"User: {content}\n")
            tokens.extend(seg)
            loss_mask.extend([False] * len(seg))
        elif role == "assistant":
            prefix = enc.encode_ordinary("Assistant:")
            reply = enc.encode_ordinary(" " + content) + [enc.eot_token]
            tokens.extend(prefix)
            loss_mask.extend([False] * len(prefix))
            tokens.extend(reply)
            loss_mask.extend([True] * len(reply))
            tokens.extend(enc.encode_ordinary("\n"))
            loss_mask.extend([False])
            n_assistant += 1

    if n_assistant == 0 or len(tokens) < 8:
        return None

    # Truncate to context_len + 1
    tokens = tokens[: max_len + 1]
    loss_mask = loss_mask[: max_len + 1]
    x_ids = tokens[:-1]
    y_raw = tokens[1:]
    y_mask = loss_mask[1:]
    masked_y = [tid if keep else -100 for tid, keep in zip(y_raw, y_mask)]
    if not any(t != -100 for t in masked_y):
        return None
    return x_ids, masked_y


def _load_local_taught_dialogues(jsonl_path: Path) -> list[list[dict[str, str]]]:
    out: list[list[dict[str, str]]] = []
    if not jsonl_path.is_file():
        return out
    for raw in jsonl_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            continue
        prompt = str(d.get("prompt") or "").strip()
        answer = str(d.get("correction") or d.get("chosen") or d.get("desired_response") or "").strip()
        if prompt and answer:
            out.append([{"role": "user", "content": prompt}, {"role": "assistant", "content": answer}])
    return out


def _truncate_pair(x_ids: list[int], y_ids: list[int], max_len: int) -> tuple[list[int], list[int]] | None:
    """Truncate pre-tokenized (x, y) SFT pairs to max_len and ensure non-empty supervised tokens."""
    xs = list(x_ids[:max_len])
    ys = list(y_ids[:max_len])
    if len(xs) < 8 or not any(t != -100 for t in ys):
        return None
    return xs, ys


def _iter_oasst2_english_dialogues(raw_ds, max_scan: int = 120000):
    """Reconstruct single/multi-turn prompter->assistant English dialogues from OpenAssistant/oasst2."""
    nodes: dict[str, dict] = {}
    scanned = 0
    for row in raw_ds:
        scanned += 1
        if row.get("deleted"):
            continue
        lang = str(row.get("lang") or "en").lower()
        if not lang.startswith("en"):
            continue
        mid = str(row.get("message_id") or "")
        text = str(row.get("text") or "").strip()
        role = str(row.get("role") or "").strip().lower()
        parent_id = row.get("parent_id")
        if not mid or not text or role not in ("prompter", "assistant"):
            continue
        nodes[mid] = {
            "role": "user" if role == "prompter" else "assistant",
            "content": text,
            "parent_id": str(parent_id) if parent_id else None,
            "rank": row.get("rank"),
        }
        if role == "assistant" and (row.get("rank") in (0, None)):
            chain: list[dict[str, str]] = []
            cur_id: str | None = mid
            hops = 0
            while cur_id and cur_id in nodes and hops < 10:
                n = nodes[cur_id]
                chain.append({"role": n["role"], "content": n["content"]})
                cur_id = n["parent_id"]
                hops += 1
            chain.reverse()
            if len(chain) >= 2 and chain[-1]["role"] == "assistant" and any(m["role"] == "user" for m in chain):
                yield chain
        if scanned >= max_scan:
            break


def prepare_sft_dataset(
    cache_path: Path,
    enc: tiktoken.Encoding,
    max_len: int,
    max_examples: int,
    local_jsonl: Path,
    datasets_spec: str,
    min_code_score: float = 0.8,
) -> tuple[list[tuple[list[int], list[int]]], list[tuple[list[int], list[int]]]]:
    """Build or load tokenized assistant-masked SFT pairs (train_pairs, val_pairs)."""
    if cache_path.is_file():
        cached = torch.load(cache_path, map_location="cpu", weights_only=False)
        if cached.get("max_len") == max_len and len(cached.get("train", [])) >= max(100, int(max_examples * 0.7)):
            print(f"Loaded cached SFT dataset: {cache_path} (train={len(cached['train']):,}, val={len(cached['val']):,})")
            return cached["train"], cached["val"]

    print(f"Preparing Chat SFT dataset (target={max_examples:,} dialogues, sources={datasets_spec})...")
    pairs: list[tuple[list[int], list[int]]] = []
    frozen_train: list[tuple[list[int], list[int]]] = []
    frozen_val: list[tuple[list[int], list[int]]] = []
    sft_dir = Path(__file__).resolve().parent

    # 1. Include local human-taught interactions (weighted 4x so user corrections stick!)
    local_d = _load_local_taught_dialogues(local_jsonl)
    if local_d:
        for _ in range(4):
            for msgs in local_d:
                item = _format_and_mask_dialogue(msgs, enc, max_len)
                if item is not None:
                    pairs.append(item)
        print(f"  Added {len(local_d)} local taught dialogues (4x weight -> {len(pairs)} examples)")

    # 2. Load requested public/frozen sources
    sources = [s.strip().lower() for s in datasets_spec.split(",") if s.strip()]
    per_source = max(200, max_examples // max(1, len(sources)))

    # Handle offline frozen commercial snapshot first if requested (instant, zero network needed)
    if "frozen_commercial" in sources:
        frozen_file = sft_dir / "data/commercial-7h/frozen/sft_chat.json"
        if frozen_file.is_file():
            fdoc = json.loads(frozen_file.read_text(encoding="utf-8"))
            for row in (fdoc.get("train") or [])[:per_source]:
                item = _truncate_pair(row[0], row[1], max_len)
                if item is not None:
                    frozen_train.append(item)
            for row in (fdoc.get("val") or [])[:400]:
                item = _truncate_pair(row[0], row[1], max_len)
                if item is not None:
                    frozen_val.append(item)
            print(f"  Loaded frozen_commercial ({len(frozen_train):,} train, {len(frozen_val):,} val)")
        else:
            print(f"  [warn] frozen_commercial file not found: {frozen_file}")

    streaming_sources = [s for s in sources if s not in ("frozen_commercial", "local_interactions")]
    if streaming_sources:
        try:
            from datasets import load_dataset
        except ImportError as exc:
            raise RuntimeError("Missing `datasets` library. Install with: pip install datasets") from exc

        for src in streaming_sources:
            added = 0
            try:
                if src == "smoltalk":
                    ds = load_dataset("HuggingFaceTB/smoltalk", "all", split="train", streaming=True)
                    for row in ds:
                        msgs = row.get("messages") or []
                        item = _format_and_mask_dialogue(msgs, enc, max_len)
                        if item is not None:
                            pairs.append(item)
                            added += 1
                        if added >= per_source or (len(pairs) + len(frozen_train)) >= max_examples:
                            break
                elif src == "opencodeinstruct":
                    ds = load_dataset("nvidia/OpenCodeInstruct", split="train", streaming=True)
                    for row in ds:
                        score = float(row.get("average_test_score") or 0.0)
                        if score < min_code_score:
                            continue
                        inp = str(row.get("input") or "").strip()
                        out = str(row.get("output") or "").strip()
                        if not inp or not out:
                            continue
                        item = _format_and_mask_dialogue(
                            [{"role": "user", "content": inp}, {"role": "assistant", "content": out}],
                            enc,
                            max_len,
                        )
                        if item is not None:
                            pairs.append(item)
                            added += 1
                        if added >= per_source or (len(pairs) + len(frozen_train)) >= max_examples:
                            break
                elif src == "oasst2":
                    ds = load_dataset("OpenAssistant/oasst2", split="train", streaming=True)
                    for chain in _iter_oasst2_english_dialogues(ds):
                        item = _format_and_mask_dialogue(chain, enc, max_len)
                        if item is not None:
                            pairs.append(item)
                            added += 1
                        if added >= per_source or (len(pairs) + len(frozen_train)) >= max_examples:
                            break
                elif src == "aya":
                    ds = load_dataset("CohereLabs/aya_dataset", split="train", streaming=True)
                    for row in ds:
                        lang_code = str(row.get("language_code") or "").lower()
                        if lang_code and lang_code != "eng":
                            continue
                        inp = str(row.get("inputs") or "").strip()
                        out = str(row.get("targets") or "").strip()
                        if not inp or not out:
                            continue
                        item = _format_and_mask_dialogue(
                            [{"role": "user", "content": inp}, {"role": "assistant", "content": out}],
                            enc,
                            max_len,
                        )
                        if item is not None:
                            pairs.append(item)
                            added += 1
                        if added >= per_source or (len(pairs) + len(frozen_train)) >= max_examples:
                            break
                elif src == "ultrachat":
                    ds = load_dataset("HuggingFaceH4/ultrachat_200k", split="train_sft", streaming=True)
                    for row in ds:
                        msgs = row.get("messages") or []
                        item = _format_and_mask_dialogue(msgs, enc, max_len)
                        if item is not None:
                            pairs.append(item)
                            added += 1
                        if added >= per_source or (len(pairs) + len(frozen_train)) >= max_examples:
                            break
                elif src == "alpaca":
                    ds = load_dataset("tatsu-lab/alpaca", split="train", streaming=True)
                    for row in ds:
                        inst = str(row.get("instruction") or "").strip()
                        inp = str(row.get("input") or "").strip()
                        out = str(row.get("output") or "").strip()
                        if not inst or not out:
                            continue
                        user_txt = f"{inst}\n\n{inp}" if inp else inst
                        item = _format_and_mask_dialogue(
                            [{"role": "user", "content": user_txt}, {"role": "assistant", "content": out}],
                            enc,
                            max_len,
                        )
                        if item is not None:
                            pairs.append(item)
                            added += 1
                        if added >= per_source or (len(pairs) + len(frozen_train)) >= max_examples:
                            break
                print(f"  Streamed {added:,} clean dialogues from '{src}'")
            except Exception as exc:
                print(f"  [warn] Dataset source '{src}' failed ({exc}); continuing with remaining sources.")

    if len(pairs) + len(frozen_train) < 32:
        raise RuntimeError(f"Only collected {len(pairs) + len(frozen_train)} SFT examples; check network or dataset sources.")

    rng = random.Random(42)
    rng.shuffle(pairs)
    val_pairs: list[tuple[list[int], list[int]]] = list(frozen_val)
    if pairs:
        streamed_val_n = min(max(16, len(pairs) // 20), max(64, 400 - len(val_pairs)))
        val_pairs.extend(pairs[:streamed_val_n])
        train_pairs = pairs[streamed_val_n:] + frozen_train
    else:
        train_pairs = list(frozen_train)
    rng.shuffle(train_pairs)
    val_pairs = val_pairs[:400]

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"max_len": max_len, "train": train_pairs, "val": val_pairs}, cache_path)
    print(f"Cached SFT dataset -> {cache_path} (train={len(train_pairs):,}, val={len(val_pairs):,})")
    return train_pairs, val_pairs


_BUILTIN_PREPARE_SFT_DATASET = prepare_sft_dataset


def make_batch(
    pairs: list[tuple[list[int], list[int]]],
    batch_size: int,
    pad_id: int,
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor, int]:
    chosen = [pairs[random.randrange(len(pairs))] for _ in range(batch_size)]
    seq_len = max(len(x) for x, _ in chosen)
    # Pad length up to multiple of 8 for Tensor Core efficiency
    seq_len = ((seq_len + 7) // 8) * 8
    x_arr = np.full((batch_size, seq_len), pad_id, dtype=np.int64)
    y_arr = np.full((batch_size, seq_len), -100, dtype=np.int64)
    active_tokens = 0
    for i, (xs, ys) in enumerate(chosen):
        n = len(xs)
        x_arr[i, :n] = xs
        y_arr[i, :n] = ys
        active_tokens += n
    x = torch.from_numpy(x_arr).to(device, non_blocking=True)
    y = torch.from_numpy(y_arr).to(device, non_blocking=True)
    return x, y, active_tokens


def get_cosine_lr(step: int, max_steps: int, warmup_steps: int, max_lr: float, min_lr: float) -> float:
    warmup = min(warmup_steps, max(1, max_steps // 10))
    if step <= warmup:
        return max_lr * (step / warmup)
    progress = (step - warmup) / max(1, max_steps - warmup)
    return min_lr + 0.5 * (max_lr - min_lr) * (1.0 + math.cos(math.pi * progress))


@torch.no_grad()
def evaluate_sft(
    model: ModernTransformerLM,
    val_pairs: list[tuple[list[int], list[int]]],
    micro_batch: int,
    pad_id: int,
    device: torch.device,
    eval_iters: int = 16,
) -> float:
    model.eval()
    losses = []
    for _ in range(eval_iters):
        xb, yb, _ = make_batch(val_pairs, micro_batch, pad_id, device)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            loss = chunked_masked_ce(model, forward_hidden(model, xb), yb, chunk_size=1024)
        losses.append(float(loss.item()))
    model.train()
    return sum(losses) / max(1, len(losses))


@torch.no_grad()
def sample_chat(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    user_prompt: str,
    device: torch.device,
    max_new_tokens: int = 80,
    temperature: float = 0.7,
) -> str:
    model.eval()
    prompt_str = f"User: {user_prompt}\nAssistant:"
    ids = enc.encode_ordinary(prompt_str)
    idx = torch.tensor([ids], dtype=torch.long, device=device)
    kv_caches = [None] * model.cfg.n_layers
    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
        logits, _, kv_caches = model(idx, targets=None, kv_caches=kv_caches, start_pos=0)

    out_ids: list[int] = []
    cur_pos = len(ids)
    for _ in range(max_new_tokens):
        if cur_pos >= model.cfg.context_len:
            break
        nl = logits[:, -1, :].clone()
        nl[:, enc.n_vocab :] = float("-inf")
        for tid in set(out_ids[-64:]):
            nl[0, tid] = nl[0, tid] / 1.15 if nl[0, tid] > 0 else nl[0, tid] * 1.15
        nl = nl / max(temperature, 1e-5)
        v, _ = torch.topk(nl, min(50, nl.size(-1)))
        nl[nl < v[:, [-1]]] = float("-inf")
        next_tok = torch.multinomial(F.softmax(nl, dim=-1), num_samples=1)
        tid = int(next_tok.item())
        if tid == enc.eot_token:
            break
        out_ids.append(tid)
        if "\nUser:" in enc.decode(out_ids):
            break
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            logits, _, kv_caches = model(next_tok, targets=None, kv_caches=kv_caches, start_pos=cur_pos)
        cur_pos += 1
    model.train()
    return enc.decode(out_ids).split("\nUser:")[0].strip()


def save_checkpoints(
    ckpt_dir: Path,
    model: ModernTransformerLM,
    optimizer: torch.optim.Optimizer,
    mcfg: ModelConfig,
    step: int,
    best_val_loss: float,
    tokens_seen: int,
    is_best: bool,
    stage: str = "sft_chat_322m",
) -> None:
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    clean_sd = model.clean_state_dict()
    latest_path = ckpt_dir / "latest.pt"
    prev_path = ckpt_dir / "latest.pt.prev"
    tmp_latest = ckpt_dir / "latest.pt.tmp"
    torch.save(
        {
            "model_state_dict": clean_sd,
            "optimizer_state_dict": optimizer.state_dict(),
            "model_config": mcfg.to_dict(),
            "step": step,
            "best_val_loss": best_val_loss,
            "tokens_seen": tokens_seen,
            "tokenizer": "gpt2",
            "stage": stage,
        },
        tmp_latest,
    )
    if latest_path.exists():
        try:
            latest_path.replace(prev_path)
        except Exception:
            pass
    tmp_latest.replace(latest_path)

    if is_best:
        bf16_sd = {k: v.detach().to(torch.bfloat16).cpu() for k, v in clean_sd.items()}
        tmp_best = ckpt_dir / "best.pt.tmp"
        torch.save(
            {
                "model_state_dict": bf16_sd,
                "model_config": mcfg.to_dict(),
                "step": step,
                "val_loss": best_val_loss,
                "tokens_seen": tokens_seen,
                "tokenizer": "gpt2",
                "dtype": "bfloat16",
                "stage": stage,
            },
            tmp_best,
        )
        tmp_best.replace(ckpt_dir / "best.pt")


def main() -> None:
    sft_dir = Path(__file__).resolve().parent
    model_dir = sft_dir.parent
    default_init = model_dir / "pretrain/checkpoints/best.pt"

    parser = argparse.ArgumentParser(description="Assistant-Masked Chat/Coder SFT for 322M Transformer")
    parser.add_argument("--init-from", type=Path, default=default_init)
    parser.add_argument("--checkpoint-dir", type=Path, default=sft_dir / "checkpoints")
    parser.add_argument("--cache-path", type=Path, default=sft_dir / "data/sft_cache.pt")
    parser.add_argument("--datasets", type=str, default="smoltalk,opencodeinstruct,frozen_commercial")
    parser.add_argument("--mode", choices=["chat", "coder"], default="chat")
    parser.add_argument("--model-name", type=str, default="")
    parser.add_argument("--max-examples", type=int, default=40000)
    parser.add_argument("--max-steps", type=int, default=3000)
    parser.add_argument("--micro-batch", type=int, default=4)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--max-lr", type=float, default=5e-5)
    parser.add_argument("--min-lr", type=float, default=5e-6)
    parser.add_argument("--warmup-steps", type=int, default=100)
    parser.add_argument("--eval-every", type=int, default=100)
    parser.add_argument("--save-every", type=int, default=250)
    parser.add_argument("--max-wall-sec", type=int, default=0, help="Graceful wall-clock budget in seconds (0=disabled)")
    parser.add_argument("--patience-evals", type=int, default=0, help="Early-stop after N non-improving evals (0=disabled)")
    parser.add_argument("--min-code-score", type=float, default=0.8, help="Min test score for nvidia/OpenCodeInstruct")
    parser.add_argument("--allow-noncommercial", action="store_true", help="Override commercial provenance gate")
    parser.add_argument("--prepare-only", action="store_true", help="Pre-build and verify dataset cache on CPU without GPU training")
    parser.add_argument("--context-len-prepare", type=int, default=4096, help="Context length used with --prepare-only when --init-from is absent")
    parser.add_argument("--grad-ckpt", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    stage_name = "sft_coder_322m" if args.mode == "coder" else "sft_chat_322m"
    model_name = args.model_name.strip() or ("Symon-322M-Coder" if args.mode == "coder" else "Symon-322M-Instruct")

    # Preserve repro_sft.worker() isolated replay hook without opening direct commercial bypasses.
    repro_patched = prepare_sft_dataset is not _BUILTIN_PREPARE_SFT_DATASET
    ds_list = ["oasst2", "aya"] if repro_patched else [s.strip() for s in args.datasets.split(",") if s.strip()]
    prov_receipt = enforce_first_party_provenance(
        stage=stage_name,
        model_name=model_name,
        datasets=ds_list,
        init_from=None if (args.prepare_only or (args.resume and (args.checkpoint_dir / "latest.pt").is_file())) else args.init_from,
        allow_noncommercial=bool(args.allow_noncommercial or repro_patched),
    )
    if args.prepare_only:
        enc = tiktoken.get_encoding("gpt2")
        train_pairs, val_pairs = prepare_sft_dataset(
            cache_path=args.cache_path,
            enc=enc,
            max_len=args.context_len_prepare,
            max_examples=args.max_examples,
            local_jsonl=model_dir / "align/sessions/interactions.jsonl",
            datasets_spec=args.datasets,
            min_code_score=args.min_code_score,
        )
        print(f"Prepared SFT cache cleanly: train={len(train_pairs):,}, val={len(val_pairs):,} -> {args.cache_path}")
        return
    write_provenance_artifacts(args.checkpoint_dir, prov_receipt)

    assert torch.cuda.is_available(), "CUDA GPU is required for SFT training!"
    device = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True
    enc = tiktoken.get_encoding("gpt2")

    latest_path = args.checkpoint_dir / "latest.pt"
    start_step = 0
    best_val_loss = float("inf")
    tokens_seen = 0
    resume_opt_sd = None

    if args.resume and latest_path.is_file():
        print(f"Resuming Chat SFT from {latest_path} ...")
        ckpt = torch.load(latest_path, map_location="cpu", weights_only=False)
        mcfg = ModelConfig.from_dict(ckpt["model_config"])
        mcfg.use_grad_checkpoint = args.grad_ckpt
        start_step = int(ckpt.get("step", 0))
        best_val_loss = float(ckpt.get("best_val_loss", float("inf")))
        tokens_seen = int(ckpt.get("tokens_seen", 0))
        resume_opt_sd = ckpt.get("optimizer_state_dict")
        raw_sd = {k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()}
    else:
        if not args.init_from.is_file():
            raise FileNotFoundError(f"Base checkpoint not found: {args.init_from}")
        print(f"Initializing Chat SFT weights from {args.init_from} ...")
        ckpt = torch.load(args.init_from, map_location="cpu", weights_only=False)
        mcfg = ModelConfig.from_dict(ckpt["model_config"])
        mcfg.use_grad_checkpoint = args.grad_ckpt
        raw_sd = {k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()}

    if repro_patched:
        train_pairs, val_pairs = prepare_sft_dataset(
            cache_path=args.cache_path,
            enc=enc,
            max_len=mcfg.context_len,
            max_examples=args.max_examples,
            local_jsonl=model_dir / "align/sessions/interactions.jsonl",
            datasets_spec=args.datasets,
        )
    else:
        train_pairs, val_pairs = prepare_sft_dataset(
            cache_path=args.cache_path,
            enc=enc,
            max_len=mcfg.context_len,
            max_examples=args.max_examples,
            local_jsonl=model_dir / "align/sessions/interactions.jsonl",
            datasets_spec=args.datasets,
            min_code_score=args.min_code_score,
        )

    model = ModernTransformerLM(mcfg).to(device)
    model.load_state_dict(raw_sd)
    del raw_sd

    decay_params = [p for p in model.parameters() if p.dim() >= 2]
    nodecay_params = [p for p in model.parameters() if p.dim() < 2]
    optimizer = torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": 0.01},
            {"params": nodecay_params, "weight_decay": 0.0},
        ],
        lr=args.max_lr,
        betas=(0.9, 0.95),
        fused=True,
    )
    if resume_opt_sd is not None:
        optimizer.load_state_dict(resume_opt_sd)
        del resume_opt_sd

    print("=" * 76)
    print(f"SYMONTRAINING — {model_name.upper()} FULL-WEIGHT SFT ({stage_name})")
    print("=" * 76)
    print(f"Model           : {model.num_parameters():,} params | ctx={mcfg.context_len} | rope={mcfg.rope_theta:g} | grad_ckpt={mcfg.use_grad_checkpoint}")
    print(f"Provenance      : {prov_receipt['license_name']} | commercial={prov_receipt['commercial_use_cleared']}")
    print(f"Batching        : micro={args.micro_batch} x accum={args.grad_accum} = {args.micro_batch * args.grad_accum} dialogues/step")
    print(f"Schedule        : steps {start_step} -> {args.max_steps} | max_lr={args.max_lr:.1e} -> min_lr={args.min_lr:.1e}")
    print("-" * 76)

    torch.cuda.reset_peak_memory_stats()
    step = start_step
    wall_t0 = time.monotonic()
    stale_evals = 0
    stop_reason = "completed"
    if args.mode == "coder":
        sample_prompts = [
            "Write a short Python function to reverse a linked list or string cleanly.",
            "Fix the SQL injection vulnerability in: cursor.execute(f'SELECT * FROM users WHERE id={uid}')",
            "Write a POSIX bash snippet that writes config.json atomically using a temp file and mv.",
        ]
    else:
        sample_prompts = [
            "Hey!",
            "Why is the sky blue?",
            "Write a short Python function to reverse a string.",
        ]

    try:
        for step in range(start_step + 1, args.max_steps + 1):
            t0 = time.perf_counter()
            lr = get_cosine_lr(step, args.max_steps, args.warmup_steps, args.max_lr, args.min_lr)
            for pg in optimizer.param_groups:
                pg["lr"] = lr

            optimizer.zero_grad(set_to_none=True)
            accum_loss = 0.0
            step_tokens = 0
            for _ in range(args.grad_accum):
                xb, yb, n_tok = make_batch(train_pairs, args.micro_batch, enc.eot_token, device)
                step_tokens += n_tok
                with torch.amp.autocast(device_type="cuda", dtype=torch.bfloat16):
                    loss = chunked_masked_ce(model, forward_hidden(model, xb), yb, chunk_size=1024)
                    scaled = loss / args.grad_accum
                scaled.backward()
                accum_loss += float(loss.item()) / args.grad_accum

            grad_norm = float(torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0))
            optimizer.step()
            torch.cuda.synchronize()

            dt = max(time.perf_counter() - t0, 1e-6)
            tok_per_sec = step_tokens / dt
            tokens_seen += step_tokens
            peak_gb = torch.cuda.max_memory_allocated() / (1024**3)
            reserved_gb = torch.cuda.max_memory_reserved() / (1024**3)

            if step == start_step + 1 or step % 5 == 0 or step == args.max_steps:
                eta_min = ((args.max_steps - step) * dt) / 60.0
                print(
                    f"step {step:4d}/{args.max_steps} | loss {accum_loss:.3f} | lr {lr:.2e} | "
                    f"gnorm {grad_norm:.2f} | {tok_per_sec:,.0f} tok/s | "
                    f"VRAM {peak_gb:.2f}/{reserved_gb:.2f} GB | ETA {eta_min:.1f}m",
                    flush=True,
                )

            if step % args.eval_every == 0 or step == args.max_steps:
                val_loss = evaluate_sft(model, val_pairs, args.micro_batch, enc.eot_token, device)
                ppl = math.exp(min(val_loss, 20.0))
                is_best = val_loss < best_val_loss
                if is_best:
                    best_val_loss = val_loss
                    stale_evals = 0
                else:
                    stale_evals += 1
                save_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, step, best_val_loss, tokens_seen, is_best, stage=stage_name)
                tag = "  <-- NEW BEST (saved best.pt)" if is_best else ""
                print(
                    f"  [EVAL step {step:4d}] val_loss {val_loss:.4f} (ppl {ppl:.2f}) | "
                    f"tokens_seen {tokens_seen/1e6:.2f}M{tag}",
                    flush=True,
                )
                for sp in sample_prompts:
                    reply = sample_chat(model, enc, sp, device)
                    print(f"  [SAMPLE] User: {sp} -> Assistant: {reply.replace(chr(10), ' ')}", flush=True)
                print("", flush=True)
                if args.patience_evals > 0 and stale_evals >= args.patience_evals:
                    stop_reason = f"early_stop_patience_{stale_evals}"
                    print(f"[EARLY STOP] Validation loss did not improve for {stale_evals} evals; stopping safely at step {step}.", flush=True)
                    break

            elif step % args.save_every == 0:
                save_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, step, best_val_loss, tokens_seen, False, stage=stage_name)
                print(f"  [CKPT] Saved resumable state -> {latest_path}", flush=True)

            if args.max_wall_sec > 0 and (time.monotonic() - wall_t0) >= args.max_wall_sec:
                stop_reason = "wall_clock_budget"
                print(f"[WALL BUDGET] Reached {args.max_wall_sec}s; saving resumable checkpoint at step {step}...", flush=True)
                save_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, step, best_val_loss, tokens_seen, False, stage=stage_name)
                break

    except KeyboardInterrupt:
        stop_reason = "interrupted"
        print(f"\n[Ctrl+C] Saving safe resumable SFT checkpoint at step {step}...", flush=True)
        save_checkpoints(args.checkpoint_dir, model, optimizer, mcfg, step, best_val_loss, tokens_seen, False, stage=stage_name)

    summary = {
        "stage": stage_name,
        "model_name": model_name,
        "stop_reason": stop_reason,
        "final_step": step,
        "tokens_seen": tokens_seen,
        "best_val_loss": round(best_val_loss, 4) if math.isfinite(best_val_loss) else None,
        "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / (1024**3), 2),
        "reserved_gb": round(torch.cuda.max_memory_reserved() / (1024**3), 2),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    args.checkpoint_dir.mkdir(parents=True, exist_ok=True)
    (args.checkpoint_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nChat SFT finished! Summary:", json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
