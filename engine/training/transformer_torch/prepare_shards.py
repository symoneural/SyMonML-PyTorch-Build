"""
Step 2A: Download & Pre-Tokenize Dataset into Fast Binary Shards (.bin)
=======================================================================
Why pre-tokenize to uint16 .bin files instead of reading raw text during training?
  1. BPE compression: GPT-2 BPE (50,257 tokens) packs ~4 characters into 1 token,
     so a 1,024-token context holds ~750-800 words instead of 256 letters!
  2. uint16 storage: every GPT-2 token ID fits in 2 bytes (0..65,535), so
     500M tokens takes only ~1.0 GB on SSD!
  3. numpy.memmap: train.py maps train.bin directly from SSD with near-zero RAM
     usage and zero CPU tokenization bottleneck during GPU training.

Usage (from ~/projects/AGY with .venv active):
  # Fast default: TinyStories (~470M train tokens, ~4.7M val tokens -> ~950 MB on SSD)
  python step2/prepare_data.py --dataset tinystories

  # Quick smoke-test subset (50M tokens, takes ~10 seconds):
  python step2/prepare_data.py --dataset tinystories --max-tokens 50000000

  # Switch to real educational web text (FineWeb-Edu, e.g. 500M tokens):
  python step2/prepare_data.py --dataset fineweb-edu --max-tokens 500000000
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import tiktoken
from datasets import load_dataset
from tqdm import tqdm


def write_split_stream(
    dataset_iter,
    enc: tiktoken.Encoding,
    out_path: Path,
    max_tokens: int | None = None,
    batch_docs: int = 512,
    num_threads: int | None = None,
) -> tuple[int, int, int]:
    """
    Stream text documents -> Rust multi-threaded BPE encode -> append raw uint16 bytes to SSD.
    Returns (total_tokens, total_chars, total_docs).
    """
    eot = enc.eot_token  # End-of-Text separator (50256) so unrelated stories don't bleed together
    threads = num_threads or min(8, os.cpu_count() or 4)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    total_tokens = 0
    total_chars = 0
    total_docs = 0
    buf: list[str] = []

    pbar = tqdm(
        total=max_tokens,
        unit="tok",
        unit_scale=True,
        desc=f"Writing {out_path.name}",
    )

    def flush(fh) -> bool:
        nonlocal total_tokens, total_chars, total_docs
        if not buf:
            return False
        total_chars += sum(len(t) for t in buf)
        total_docs += len(buf)
        # Rust multi-threaded batch BPE encoding (much faster than a Python loop!)
        encoded_batch = enc.encode_ordinary_batch(buf, num_threads=threads)
        buf.clear()

        flat: list[int] = []
        for ids in encoded_batch:
            if not ids:
                continue
            flat.extend(ids)
            flat.append(eot)

        if not flat:
            return False

        reached_limit = False
        if max_tokens is not None and total_tokens + len(flat) >= max_tokens:
            keep = max_tokens - total_tokens
            flat = flat[:keep]
            reached_limit = True

        arr = np.asarray(flat, dtype=np.uint16)
        fh.write(arr.tobytes())
        total_tokens += len(arr)
        pbar.update(len(arr))
        return reached_limit

    with out_path.open("wb") as fh:
        for row in dataset_iter:
            text = row.get("text", "")
            if not text:
                continue
            buf.append(text)
            if len(buf) >= batch_docs:
                if flush(fh):
                    break
        if buf and (max_tokens is None or total_tokens < max_tokens):
            flush(fh)

    pbar.close()
    return total_tokens, total_chars, total_docs


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-tokenize text into uint16 .bin shards")
    parser.add_argument(
        "--dataset",
        choices=["tinystories", "fineweb-edu"],
        default="tinystories",
        help="Dataset to download and tokenize (default: tinystories)",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Optional cap on training tokens (default: full TinyStories, or 500M for FineWeb-Edu)",
    )
    parser.add_argument(
        "--val-tokens",
        type=int,
        default=5_000_000,
        help="Validation token budget for streaming datasets without a separate val split",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output folder (default: data/<dataset>)",
    )
    args = parser.parse_args()

    training_root = Path(__file__).resolve().parents[3] / "training"
    m322 = training_root / "symon-322m-instruct"
    default_out = (m322 / "labs/tinystories/data") if args.dataset == "tinystories" else (m322 / "pretrain/data")
    out_dir = args.out_dir or default_out
    enc = tiktoken.get_encoding("gpt2")
    assert enc.n_vocab < 65536, "uint16 requires vocab < 65,536"

    print("=" * 70)
    print(f"STEP 2A: BPE DATA PREPARATION ({args.dataset})")
    print("=" * 70)
    print(f"Tokenizer : tiktoken gpt2 (vocab={enc.n_vocab:,}, EOT={enc.eot_token}, dtype=uint16)")
    print(f"Output dir: {out_dir}")

    t0 = time.perf_counter()

    if args.dataset == "tinystories":
        # TinyStories already has clean train & validation splits on Hugging Face
        val_ds = load_dataset("roneneldan/TinyStories", split="validation", streaming=True)
        train_ds = load_dataset("roneneldan/TinyStories", split="train", streaming=True)

        val_toks, val_chars, val_docs = write_split_stream(
            val_ds, enc, out_dir / "val.bin", max_tokens=args.val_tokens
        )
        train_toks, train_chars, train_docs = write_split_stream(
            train_ds, enc, out_dir / "train.bin", max_tokens=args.max_tokens
        )
    else:
        # FineWeb-Edu 10B sample is train-only -> carve off the first --val-tokens for val.bin
        train_cap = args.max_tokens or 500_000_000
        stream = iter(
            load_dataset(
                "HuggingFaceFW/fineweb-edu",
                name="sample-10BT",
                split="train",
                streaming=True,
            )
        )
        val_toks, val_chars, val_docs = write_split_stream(
            stream, enc, out_dir / "val.bin", max_tokens=args.val_tokens
        )
        train_toks, train_chars, train_docs = write_split_stream(
            stream, enc, out_dir / "train.bin", max_tokens=train_cap
        )

    dt = time.perf_counter() - t0
    chars_per_tok = (train_chars + val_chars) / max(1, train_toks + val_toks)
    train_mb = (out_dir / "train.bin").stat().st_size / (1024 ** 2)
    val_mb = (out_dir / "val.bin").stat().st_size / (1024 ** 2)

    meta = {
        "dataset": args.dataset,
        "tokenizer": "gpt2",
        "vocab_size": enc.n_vocab,
        "eot_token": enc.eot_token,
        "dtype": "uint16",
        "train_tokens": train_toks,
        "val_tokens": val_toks,
        "train_docs": train_docs,
        "val_docs": val_docs,
        "chars_per_token": round(chars_per_tok, 2),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    print("\n" + "=" * 70)
    print("DONE! Binary shards written to SSD:")
    print(f"  train.bin : {train_toks:>13,} tokens ({train_docs:,} docs) -> {train_mb:.1f} MB")
    print(f"  val.bin   : {val_toks:>13,} tokens ({val_docs:,} docs) -> {val_mb:.1f} MB")
    print(f"  BPE ratio : {chars_per_tok:.2f} characters per token (~{chars_per_tok:.1f}x denser than Step 1!)")
    print(f"  Elapsed   : {dt:.1f}s")
    print("=" * 70)


if __name__ == "__main__":
    main()
