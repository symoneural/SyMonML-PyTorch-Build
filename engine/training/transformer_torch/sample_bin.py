"""
Step 2D: Standalone KV-Cached Inference & Live Streaming Sampler (322M Model)
=============================================================================
Loads your trained BF16 checkpoint (~615 MB on SSD) onto the RTX 5070 Ti and
streams generated text live token-by-token using:
  - 4:1 GQA KV-cache (~24 MB for a full 1,024-token sequence!)
  - Temperature + top-k + top-p (nucleus) sampling
  - Exact VRAM and tokens/sec telemetry (compare ~0.65 GB inference vs ~12.4 GB training!)

Usage:
  python step2/sample.py
  python step2/sample.py --temp 0.7 --top-p 0.9 --max-tokens 250
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")

import tiktoken
import torch
import torch.nn.functional as F

import sys
from pathlib import Path as _Path

_REPO_ROOT = str(_Path(__file__).resolve().parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM


def filter_top_k_top_p(
    logits: torch.Tensor, top_k: int = 50, top_p: float = 0.9
) -> torch.Tensor:
    """Keep only the highest-probability tokens before sampling to cut off noisy tail words."""
    if top_k > 0:
        k = min(top_k, logits.size(-1))
        cutoff = torch.topk(logits, k).values[..., -1, None]
        logits = logits.masked_fill(logits < cutoff, float("-inf"))

    if 0.0 < top_p < 1.0:
        sorted_logits, sorted_idx = torch.sort(logits, descending=True, dim=-1)
        cum_probs = torch.cumsum(F.softmax(sorted_logits, dim=-1), dim=-1)
        # Shift mask right by 1 so we always keep at least the top token
        remove = cum_probs > top_p
        remove[..., 1:] = remove[..., :-1].clone()
        remove[..., 0] = False
        sorted_logits = sorted_logits.masked_fill(remove, float("-inf"))
        logits = torch.empty_like(logits).scatter_(-1, sorted_idx, sorted_logits)

    return logits


@torch.no_grad()
def stream_generate(
    model: ModernTransformerLM,
    enc: tiktoken.Encoding,
    prompt: str,
    device: torch.device,
    max_new_tokens: int = 200,
    temperature: float = 0.8,
    top_k: int = 50,
    top_p: float = 0.9,
) -> tuple[int, float]:
    """
    Two-phase KV-cached generation (the exact algorithm inside vLLM / llama.cpp / Ollama):
      1. Prefill : run the entire prompt once in parallel -> populates K & V caches for all 24 layers.
      2. Decode  : feed ONLY 1 new token per step, reusing cached K & V -> O(1) compute per token!
    """
    ids = enc.encode_ordinary(prompt)
    if not ids:
        ids = [enc.eot_token]

    idx = torch.tensor([ids], dtype=torch.long, device=device)
    kv_caches = [None] * model.cfg.n_layers

    if device.type == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()

    # Phase 1: Prefill
    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
        logits, _, kv_caches = model(idx, targets=None, kv_caches=kv_caches, start_pos=0)

    print(prompt, end="", flush=True)
    cur_pos = len(ids)
    n_generated = 0
    generated_ids: list[int] = []
    printed_text = ""

    # Phase 2: Token-by-token KV-cached decode (UTF-8-safe live streaming!)
    for _ in range(max_new_tokens):
        if cur_pos >= model.cfg.context_len:
            break

        next_logits = logits[:, -1, :] / max(temperature, 1e-5)
        next_logits[:, enc.n_vocab :] = float("-inf")  # Mask out padded vocab slots
        next_logits = filter_top_k_top_p(next_logits, top_k=top_k, top_p=top_p)

        probs = F.softmax(next_logits, dim=-1)
        next_token = torch.multinomial(probs, num_samples=1)
        tok_id = int(next_token.item())
        if tok_id == enc.eot_token:
            break

        generated_ids.append(tok_id)
        full_text = enc.decode(generated_ids)
        # Hold incomplete multi-byte UTF-8 sequences (like curly apostrophes) until the next token completes them
        if not full_text.endswith("\ufffd"):
            delta = full_text[len(printed_text) :]
            if delta:
                print(delta, end="", flush=True)
                printed_text = full_text
        n_generated += 1

        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            logits, _, kv_caches = model(
                next_token, targets=None, kv_caches=kv_caches, start_pos=cur_pos
            )
        cur_pos += 1

    # Flush any trailing decoded bytes at end of generation
    if generated_ids:
        final_text = enc.decode(generated_ids)
        if len(final_text) > len(printed_text):
            print(final_text[len(printed_text) :], end="", flush=True)

    if device.type == "cuda":
        torch.cuda.synchronize()
    dt = time.perf_counter() - t0
    print()
    return n_generated, dt


def main() -> None:
    parser = argparse.ArgumentParser(description="Interactive KV-cached sampler for Step 2 model")
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=Path(__file__).resolve().parent / "tinystories_322m" / "checkpoints" / "best.pt",
        help="Path to best.pt (or latest.pt)",
    )
    parser.add_argument("--max-tokens", type=int, default=200)
    parser.add_argument("--temp", type=float, default=0.8)
    parser.add_argument("--top-k", type=int, default=50)
    parser.add_argument("--top-p", type=float, default=0.9)
    args = parser.parse_args()

    if not args.checkpoint.exists():
        raise FileNotFoundError(
            f"Checkpoint not found: {args.checkpoint}\n"
            f"Run Step 2C first: python step2/train.py --max-steps 100 --eval-every 25 --save-every 50"
        )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    enc = tiktoken.get_encoding("gpt2")

    # 1. SSD -> System RAM
    print(f"Loading {args.checkpoint} ({args.checkpoint.stat().st_size / (1024**2):.1f} MB on SSD)...")
    ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    mcfg.use_grad_checkpoint = False

    # 2. Build model in BF16 for crisp, minimal-VRAM inference (~615 MB vs ~1.2 GB FP32!)
    model = ModernTransformerLM(mcfg).to(dtype=torch.bfloat16)
    model.load_state_dict(ckpt["model_state_dict"])

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
        before_mb = torch.cuda.memory_allocated() / (1024 ** 2)
    else:
        before_mb = 0.0

    # 3. System RAM -> GPU VRAM
    model = model.to(device).eval()
    if device.type == "cuda":
        torch.cuda.synchronize()
        after_mb = torch.cuda.memory_allocated() / (1024 ** 2)
    else:
        after_mb = 0.0

    val_loss = ckpt.get("val_loss", ckpt.get("best_val_loss", None))
    step = ckpt.get("step", "?")
    print(f"Loaded step {step} | val_loss={val_loss} | params={model.num_parameters()/1e6:.2f}M")
    print(f"GPU VRAM before model.to('cuda'): {before_mb:.1f} MB")
    print(f"GPU VRAM after  model.to('cuda'): {after_mb:.1f} MB ({after_mb/1024:.2f} GB BF16 weights!)")
    print(
        f"Sampling settings: temp={args.temp}, top_k={args.top_k}, top_p={args.top_p}, "
        f"max_tokens={args.max_tokens}"
    )
    print("\nType a story starter (e.g. 'Once upon a time, a brave little dog') or 'quit' to exit.\n")

    while True:
        try:
            prompt = input(">>> ")
        except (EOFError, KeyboardInterrupt):
            break
        if prompt.strip().lower() in {"quit", "exit"}:
            break
        if not prompt.strip():
            prompt = "Once upon a time,"

        print()
        n_tok, dt = stream_generate(
            model,
            enc,
            prompt,
            device,
            max_new_tokens=args.max_tokens,
            temperature=args.temp,
            top_k=args.top_k,
            top_p=args.top_p,
        )
        peak_mb = torch.cuda.max_memory_allocated() / (1024 ** 2) if device.type == "cuda" else 0.0
        print(
            f"\n[{n_tok} BPE tokens in {dt:.2f}s ({n_tok / max(dt, 1e-6):.1f} tok/s) | "
            f"Inference peak VRAM: {peak_mb:.1f} MB ({peak_mb/1024:.2f} GB) vs 12.42 GB training!]\n"
        )


if __name__ == "__main__":
    main()
