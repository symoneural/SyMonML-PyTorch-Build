# Learn By Bin (`learn_by_bin/`) — High-Speed `.bin` `uint16` Shard Pretraining

Scope: **High-throughput multi-hundred-million & multi-billion-token pretraining** using Rust `tiktoken` GPT-2 BPE (`50,257` vocab) packed into flat 2-byte `uint16` `.bin` shards and streamed straight from NVMe SSD via `numpy.memmap` at **`~30.7k BPE tok/s`** on your RTX 5070 Ti.

## Shared `.bin` Pipeline Files (Right Here!)
- `prepare_shards.py` — Streams Hugging Face datasets into `uint16` `train.bin`, `val.bin`, and `meta.json`
- `train_bin.py` — Production BF16 + per-block `torch.compile` + WSD + gradient accumulation + `14.8 GB` VRAM guard trainer
- `sample_bin.py` — `0.65 GB` BF16 2-phase KV-cached streaming sampler (`~54.5 BPE tok/s`)

## Tracks Inside `learn_by_bin/`

| Track | Status | Dataset & Budget | Recommended Final Checkpoint |
| :--- | :---: | :--- | :--- |
| **[`tinystories_322m/`](tinystories_322m/README.md)** | `[In Progress]` | `474.0M` BPE tokens (`913 MB`), caught step-55 phase transition (`val 4.18`) | `learn_by_bin/tinystories_322m/checkpoints/best.pt` (`2k` steps, `val ≤ 2.10`) |
| **[`fineweb_322m/`](fineweb_322m/README.md)** | `[97% Done]` | `2.50B` BPE tokens (`4.78 GB`), 18k WSD steps @ `mb=9` (`15.3 GiB`, `30.7k tok/s`) | `learn_by_bin/fineweb_322m/checkpoints/best.pt` (`18k`, `val ≤ 3.05`; currently `3.0979` @ `17k`) |
| **[`long_context_322m/`](long_context_322m/README.md)** | `[Planned]` | `~300M` long-doc (`≥ 4k` tok) shards, RoPE `theta: 10k → 100k`, `--grad-ckpt` | `learn_by_bin/long_context_322m/checkpoints/best.pt` (`4,096` ctx) |
| **[`moe_sparse_600m/`](moe_sparse_600m/README.md)** | `[Planned]` | Reuses `2.50B` FineWeb-Edu shards with `8`-expert Top-2 Sparse MoE (`~600M` total / `~220M` active) | `learn_by_bin/moe_sparse_600m/checkpoints/best.pt` (`val ≤ 2.95`) |

## Quick Commands
```bash
bash learn_by_bin/fineweb_322m/run_15k.sh        # Max-VRAM 15.3 GiB (~30.7k tok/s)
bash learn_by_bin/fineweb_322m/sample.sh         # Chat/prompt best.pt (0.65 GB VRAM)
```
