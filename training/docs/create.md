# Transformer From Scratch — Architecture & Build Log (`SymonModelTraining`)

This project builds two decoder-only Transformers from scratch in pure PyTorch (modern causal self-attention, RoPE, and MLP/SwiGLU building blocks) with **~10 standard PyTorch building blocks** — no hidden frameworks, no magic:

1. **Tiny Transformer (`10.75M` params · `train/train_tiny.py`)** — Fast character-level baseline trained on TinyShakespeare (`data/tiny_shakespeare/tiny_shakespeare.txt`) to prove the entire SSD → RAM → VRAM → checkpoint → inference loop in under a minute.
2. **Modern 322M Transformer (`322.1M` params · `model/model_322m.py`, `train/train_322m.py`)** — Production Symon architecture (RoPE, 4:1 GQA, QK-Norm, SwiGLU, tied embeddings, GPT-2 BPE `uint16` memmap, per-block `torch.compile`, chunked CE, WSD schedule, KV-cached streaming) trained on TinyStories (`data/tinystories/`) and FineWeb-Edu (`data/fineweb-edu/`).

---

## 1. The 5-Stage Data & Hardware Flow

```text
SSD (data/tiny_shakespeare/ or uint16 .bin shards in data/)
  -> System RAM (numpy.memmap zero-RAM streaming + pinned batches)
    -> GPU VRAM via model.to("cuda") (weights & batches over PCIe to RTX 5070 Ti)
      -> Training Loop in BF16 (forward -> chunked CE loss -> backward -> fused AdamW)
        -> SSD Checkpoints (best.pt BF16 / latest.pt full resumable) + KV-Cached Generation
```

## 2. The ~10 PyTorch Building Blocks

| Component | PyTorch API | Reference |
| :--- | :--- | :--- |
| Core neural layers | `nn.Embedding`, `nn.Linear`, `nn.RMSNorm`, `nn.GELU`, `F.silu`, `nn.Dropout`, `nn.ModuleList` | `torch.nn` docs |
| Causal self-attention | `F.scaled_dot_product_attention(..., is_causal=True, enable_gqa=...)` | PyTorch SDPA / FlashAttention |
| Loss & sampling | `F.cross_entropy`, `F.softmax`, `torch.multinomial` | `torch.nn.functional` |
| Mixed precision (BF16) | `torch.amp.autocast("cuda", dtype=torch.bfloat16)` + `allow_tf32 = True` | `torch.amp` docs |
| GPU & VRAM telemetry | `model.to("cuda")`, `torch.cuda.memory_allocated()`, `max_memory_allocated()`, `memory_reserved()` | `torch.cuda` docs |
| Training loop & saving | `torch.optim.AdamW(..., fused=True)`, `zero_grad`, `loss.backward()`, `clip_grad_norm_`, `optimizer.step()`, `torch.save()` | PyTorch Optimization docs |

## 3. Architecture Blueprint

```text
token IDs (B, T)
  -> Token Embedding (+ learned pos_emb in train_tiny.py; RoPE inside attention in model_322m.py)
  -> N × TransformerBlock:
       x = x + CausalAttention(RMSNorm(x))       # tokens share context across time
       x = x + MLP(RMSNorm(x))                   # tokens transform features (~2/3 of params)
  -> Final RMSNorm -> Tied LM Head Linear -> next-token logits
```

---

## 4. Environment & Hardware Setup `[Done]`

- **GPU & Driver:** NVIDIA RTX 5070 Ti (`16,303 MiB` GDDR7, CUDA `13.4` driver), `Python 3.13.5`, isolated in `~/SymonModelTraining/.venv` with `torch 2.15.0+cu132`, `Triton 3.9.0`, `numpy`, `tiktoken`, `datasets`, `tqdm`, `tensorboard`.
- **Raw CUDA VRAM Proof:** Allocated a `4096 × 4096` BF16 tensor on CUDA (`32.0 MB`) and computed `y = x @ x` (`32.0 MB`) → confirmed **`64.0 MB`** exact via `torch.cuda.memory_allocated()`.
- **Headless Compute Mode (`scripts/gpu-display-mode.sh`):** Moved Linux X11 + Mesa onto the secondary AMD Radeon R5 340 (`PCI:2:0:0`), dropping RTX 5070 Ti idle VRAM **`1,413 MiB → 18 MiB`** (**`+1.36 GB` reclaimed**, `4–5 W` idle):
  ```bash
  bash scripts/gpu-display-mode.sh status
  sudo bash scripts/gpu-display-mode.sh compute --restart   # headless CUDA compute
  sudo bash scripts/gpu-display-mode.sh normal --restart    # restore dual monitors
  ```

---

## 5. Tiny Transformer (`10.75M` · TinyShakespeare) `[Done]`

Built in [`train/train_tiny.py`](../train/README.md) + [`sample/sample_tiny.py`](../sample/README.md) (`D_MODEL=384`, `N_HEADS=6`, `N_LAYERS=6`, `CONTEXT_LEN=256`, `BATCH_SIZE=64`, `65`-char vocab on `data/tiny_shakespeare/tiny_shakespeare.txt`):

- **Baseline run (uncompiled, 600 steps):** ~14s (`~685k chars/s`), loss `4.32 → 1.91`, peak `1,639 MB` PyTorch (`2,206 MiB` `nvidia-smi` `Type: C`).
- **Compiled run (`torch.compile` + fused AdamW, `DROPOUT=0.2`, 2,500 steps):**
  - Throughput jumped to **`~830k–846k chars/s`** (**+22% faster**), VRAM dropped to `1,602 MB` PyTorch (`2,114 MiB` `nvidia-smi`).
  - Saved best validation checkpoint (`val_loss = 1.493` at step `2,250`, catching overfitting at step `2,500`) to `checkpoints/tiny_transformer/best.pt` (`41.0 MB`) plus `latest.pt`.
- **Standalone inference (`sample/sample_tiny.py`):** Loads `checkpoints/tiny_transformer/best.pt` in `eval()` + `@torch.no_grad()` using only **`96.0 MB`** peak VRAM (**~17× smaller** than training).
- **Launchers:** [`training_scripts/tiny_transformer/`](../training_scripts/tiny_transformer/README.md) (`train_tiny_shakespeare.sh`, `sample_tiny_shakespeare.sh`).

---

## 6. Modern 322M Transformer (`config/`, `model/`, `prepare/`, `train/`, `sample/`, `test_sanity/`) `[Done]`

Modular Symon Transformer architecture (**`322,097,152` params**: `24L, d=1024, 16Q/4KV GQA, head_dim=64, RoPE theta=10,000, QK-Norm, SwiGLU d_ff=2816, ctx=1024, vocab=50,304`, tied embeddings, per-block `torch.compile`, `ce_chunk=2048`, `expandable_segments:True`, 2-phase KV-cache):

- **Tokenized Data Shards (`prepare/prepare_data.py`):**
  - **TinyStories (`data/tinystories/`):** `473,992,006` train tokens (`904.1 MB`) + `4,765,918` val tokens (`9.1 MB`) in `93.7s` (`4.01` chars/tok).
  - **FineWeb-Edu (`data/fineweb-edu/`):** `2,500,000,000` train tokens (`4,768.4 MB`) + `5,000,000` val tokens (`9.5 MB`) in `399.2s` (`4.60` chars/tok).
- **VRAM Preflight Sweep (`model/model_322m.py`):**
  - **`mb=8` (`grad_ckpt=False`):** `12.13 / 12.42 GB` preflight → `13.33 / 13.66 GB` in `train_322m.py` (`14,422 MiB` `nvidia-smi`, `~30,500 tok/s`).
  - **`mb=9` (`grad_ckpt=False`):** `12.99 / 13.29 GB` preflight → **`14.19 / 14.51 GB`** in `train_322m.py` (**`15,288 MiB` `nvidia-smi`**, **`~30,710 tok/s`** — max-VRAM headless winner!).
  - **`mb=10` (`grad_ckpt=False`):** `13.85 / 14.13 GB` preflight (`30,011 tok/s`) — too close to OOM once `train_322m.py`'s `+1.20 GB` persistent gradient-accumulation buffer is added.
- **TinyStories Smoke Validation (`checkpoints/tinystories_322m/`):**
  - 100 steps (`13.1M` tokens, ~7 min) at **`30,565 BPE tok/s`**; caught live grammar phase transition at step `55` (`gnorm 0.44 → 3.82`, `val_loss 10.995 → 4.1787`, `ppl 65.28`).
- **FineWeb-Edu 18,000-Step Pretraining (`checkpoints/fineweb_322m/`):**
  - **Steps 1 → 8,500:** `mb=8 × accum=16` (`131,072 tok/step`, `13.33 / 13.66 GB` PyTorch, `14,422 MiB` `nvidia-smi`, `~30,500 tok/s`).
  - **Steps 8,501 → 18,000:** Resumed seamlessly into `mb=9 × accum=14` (`129,024 tok/step`, **`14.19 / 14.51 GB`** PyTorch, **`15,288 MiB`** `nvidia-smi`, **`~30,710 tok/s`**) via `training_scripts/fineweb_322m/train_mb9_15k.sh`.
  - **WSD Cosine Cooldown (`16,200 → 18,000`):** `val_loss` dropped to **`3.0979` (`ppl 22.15`)** at step `17,000` (`2,210.7M` tokens seen, saved in `checkpoints/fineweb_322m/best.pt`), with `train_loss < 3.0` (`2.919–2.945`) by step `17,460`.
- **KV-Cached Streaming Inference (`sample/sample_322m.py`):**
  - Loads BF16 `best.pt` (`712.7 MB` SSD → `614.5 MB` tied VRAM → **`661.5–666.6 MB` / `0.65 GB`** peak with 4:1 GQA KV-cache, **~21–22× smaller** than training) at **`52.8–54.5 BPE tok/s`**.
- **Automated CUDA Sanity Suite (`test_sanity/test_sanity.py`):**
  - **5/5 PASSED**: tied embeddings `data_ptr`, KV-cache equivalence (`max_abs_diff = 2.38e-07`), compile + AdamW resume round-trip (`0` `_orig_mod` keys), 4 `uint16` shards verified, `checkpoints/fineweb_322m/best.pt` smoke load.

---

## 7. Checkpoints, Launchers & Next Phase

- **Checkpoint anatomy (`*.pt`):** Every `.pt` file schema, byte calculation, and atomic save mechanism is documented in [`checkpoints/README.md`](../checkpoints/README.md).
- **Training & sampling launchers:** Mirrored 1-to-1 with `checkpoints/` inside [`training_scripts/`](../training_scripts/README.md) (`common/`, `tiny_transformer/`, `tinystories_322m/`, `fineweb_322m/`).
- **Post-Training (Planned):** Supervised Fine-Tuning (SFT) + optional DPO/RL on top of the finished 18,000-step `checkpoints/fineweb_322m/best.pt` base model to build an instruction-following chat model.
