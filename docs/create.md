# Transformer From Scratch — Quick Reference (`SymonModelTraining`)

This project builds a decoder-only Transformer (same core blueprint as GPT / Llama / Qwen / nanoGPT) using **~10 standard PyTorch building blocks** — no hidden frameworks, no magic.

## 1. The 5-Stage Data & Hardware Flow

```text
SSD (input.txt / uint16 .bin shards)
  -> System RAM (numpy.memmap zero-RAM streaming + pinned batches)
    -> GPU VRAM via model.to("cuda") (weights & batches over PCIe to RTX 5070 Ti)
      -> Training Loop in BF16 (forward -> chunked CE loss -> backward -> fused AdamW)
        -> SSD Checkpoints (best.pt BF16 / latest.pt full resumable) + KV-Cached Generation
```

## 2. The ~10 PyTorch Building Blocks

| Component | PyTorch API | Where to Look It Up |
| :--- | :--- | :--- |
| Core neural layers | `nn.Embedding`, `nn.Linear`, `nn.RMSNorm`, `nn.GELU`, `F.silu`, `nn.Dropout`, `nn.ModuleList` | Official `torch.nn` docs |
| Causal self-attention | `F.scaled_dot_product_attention(..., is_causal=True, enable_gqa=...)` | Official PyTorch SDPA / FlashAttention docs — fused `softmax(QKᵀ / √d) · V` |
| Loss & sampling | `F.cross_entropy`, `F.softmax`, `torch.multinomial` | Official `torch.nn.functional` & `torch` docs |
| Mixed precision (BF16) | `torch.amp.autocast("cuda", dtype=torch.bfloat16)` + `allow_tf32 = True` | Official `torch.amp` (Automatic Mixed Precision) docs |
| GPU & VRAM telemetry | `model.to("cuda")`, `torch.cuda.memory_allocated()`, `torch.cuda.max_memory_allocated()`, `memory_reserved()` | Official `torch.cuda` / CUDA Semantics docs |
| Training loop & saving | `torch.optim.AdamW(..., fused=True)`, `zero_grad`, `loss.backward()`, `clip_grad_norm_`, `optimizer.step()`, `torch.save()` | Official PyTorch Quickstart & Optimization tutorials |

## 3. Architecture Blueprint

```text
token IDs (B, T)
  -> Token Embedding (+ pos_emb in Step 1; RoPE inside attention in Step 2)
  -> N × TransformerBlock:
       x = x + CausalAttention(RMSNorm(x))       # tokens share context across time
       x = x + MLP(RMSNorm(x))                   # tokens transform features (~2/3 of params)
  -> Final RMSNorm -> Tied LM Head Linear -> next-token logits
```

Modern defaults used here (and in Llama / Qwen / Mistral):
- **Pre-Norm `RMSNorm`** instead of Post-LayerNorm (faster, more stable)
- **QK-Norm** (Step 2: per-head `RMSNorm` on `Q` and `K` to prevent attention logit spikes in BF16)
- **`bias=False`** on linear projections
- **Fused SDPA** (`is_causal=True`, `enable_gqa=True` in Step 2)
- **Weight tying** between `token_emb` and `lm_head` (saves `51.5M` params in Step 2!)

## 4. Step-by-Step Build Log

### Step 1A — Verify Linux GPU & Python `[Done]`
Confirmed NVIDIA RTX 5070 Ti (`16,303 MiB`, CUDA `13.4` driver, `~1.4 GB` used by KDE desktop in normal mode) and `Python 3.13.5`:
```bash
nvidia-smi
python --version
```

### Step 1B — Create & Activate Virtual Environment `[Done]`
Isolated project packages inside `~/SymonModelTraining/.venv`:
```bash
python -m venv .venv
source .venv/bin/activate
which python
```

### Step 1C — Configure `requirements.txt` & Install CUDA PyTorch `[Done]`
Installed `torch` (`2.15.0+cu132`, `Triton 3.9.0`), `numpy`, `tiktoken`, `datasets`, `tqdm`, and `tensorboard`.

### Step 1D — Verify Python → RTX 5070 Ti VRAM `[Done]`
Allocated a `4096 × 4096` BF16 tensor on CUDA (`32.0 MB`) and multiplied `y = x @ x` (`32.0 MB`), confirming **`64.0 MB`** live VRAM:
```bash
python -c "import torch; x = torch.randn(4096, 4096, device='cuda', dtype=torch.bfloat16); y = x @ x; print('PyTorch:', torch.__version__, '| GPU:', torch.cuda.get_device_name(0), '| VRAM used:', round(torch.cuda.memory_allocated()/1024**2, 1), 'MB')"
```

### Step 1E — Train Step 1 Tiny Transformer (`step1_tiny_transformer.py`) `[Done]`
Built and documented a **10.75M-parameter** decoder-only Transformer (`D_MODEL=384`, `N_HEADS=6`, `N_LAYERS=6`, `CONTEXT_LEN=256`, `BATCH_SIZE=64`) on TinyShakespeare:
- Initial uncompiled 600-step run finished in **~14 seconds** (`~685k chars/s`), dropping loss `4.32 → 1.91`
- Saved trained weights (`41.0 MB` FP32) to `checkpoints/step1_tiny_transformer.pt`
- Peak PyTorch VRAM: `1,639 MB` (`2,206 MiB` in `nvidia-smi` under `Type: C`)

### Step 1F — Standalone Inference (`sample.py`) `[Done]`
Loaded `checkpoints/step1_tiny_transformer.pt` in `eval()` / `@torch.no_grad()` mode:
- **Inference peak VRAM:** **`96.0 MB`** (`41.0 MB` weights + `~55 MB` forward buffers — **~17× less** than training!)

### Step 1G — Upgrade Step 1 (`torch.compile`, Fused AdamW, 2,500 Steps, Best-Val Saving) `[Done]`
Upgraded `step1_tiny_transformer.py` (`USE_COMPILE=True`, `fused=True`, `DROPOUT=0.2`, `MAX_STEPS=2500`, best-`val_loss` saving via `raw_model.state_dict()`):
- **Throughput:** jumped `~685k → ~830k–846k chars/s` (**+22% faster**)
- **VRAM:** dropped `2,206 → 2,114 MiB` in `nvidia-smi` (`1,639 → 1,602 MB` PyTorch peak)
- **Best checkpoint:** `val_loss 1.493` at step `2,250` (caught overfitting at step `2,500`: `train_loss 1.306`, `val_loss 1.495`)
- Launcher: `bash TrainingScripts/01_step1_tiny_shakespeare.sh`

#### Checkpoint Compatibility Checklist (`sample.py` Contract)
1. **Save `raw_model.state_dict()`** (or `model.clean_state_dict()` in Step 2) — never raw compiled wrappers with `_orig_mod.` prefixes.
2. **Preserve required dict keys** (`"model_state_dict"`, `"chars"` / `"tokenizer"`, `"config"` / `"model_config"`).
3. **Do not rename layers or swap block structure in-place** inside an existing checkpoint family.
4. **Always store tokenizer/vocab metadata** alongside the weights.

---

### Step 2 — Modern Full-Scale Transformer (`322.10M` Params, `< 15 GB` PyTorch Cap) `[Done]`
Built inside `step2/` (keeping Step 1 completely intact):

- **Step 2A — TinyStories BPE Shards (`step2/prepare_data.py`) `[Done]`:**
  Streamed `roneneldan/TinyStories` with Rust `tiktoken` (`gpt2`, `50,257` vocab, `uint16`) in `93.7s`:
  - `step2/data/tinystories/train.bin`: **`473,992,006` tokens** (`904.1 MB`, `4.01` chars/tok)
  - `step2/data/tinystories/val.bin`: **`4,765,918` tokens** (`9.1 MB`)
- **Step 2B — Modern Model & VRAM Preflight Sweep (`step2/model.py`) `[Done]`:**
  `24L, d=1024, 16Q/4KV GQA, head_dim=64, RoPE (theta=10,000), QK-Norm, SwiGLU (d_ff=2816), ctx=1024, vocab=50,304`, tied weights (`322,097,152` params), per-block `torch.compile`, `ce_chunk=2048`, `expandable_segments:True`, KV-cache.
  - Preflight verified across `micro_batch = 4, 8, 9, 10` (`grad_ckpt=False`) and `micro_batch = 8, 16` (`grad_ckpt=True`):
    - **`mb=8` (`grad_ckpt=False`):** `12.13 / 12.42 GB` preflight → `13.33 / 13.66 GB` in `train.py` (`14,422 MiB` `nvidia-smi`, `~30,500 tok/s`)
    - **`mb=9` (`grad_ckpt=False`):** `12.99 / 13.29 GB` preflight → **`14.19 / 14.51 GB`** in `train.py` (**`15,288 MiB` `nvidia-smi`**, **`~30,710 tok/s`** — max-VRAM headless champion!)
    - **`mb=10` (`grad_ckpt=False`):** `13.85 / 14.13 GB` preflight (`30,011 tok/s`) — leaves too little headroom once `train.py`'s `+1.20 GB` persistent gradient buffer is added during `grad_accum` (`~15.37 GB` PyTorch / `~16.15 GiB` `nvidia-smi`).
- **Step 2B Workstation Upgrade — Headless RTX 5070 Ti Compute Mode (`scripts/gpu-display-mode.sh`) `[Done]`:**
  Moved X11 + Mesa OpenGL onto secondary AMD Radeon R5 340 (`PCI:2:0:0`), dropping RTX 5070 Ti idle VRAM **`1,413 MiB → 18 MiB`** (`+1.36 GB` reclaimed, `4–5 W` idle):
  ```bash
  bash scripts/gpu-display-mode.sh status
  sudo bash scripts/gpu-display-mode.sh compute --restart   # headless CUDA compute
  sudo bash scripts/gpu-display-mode.sh normal --restart    # restore dual monitors
  ```
- **Step 2C — Full-Scale Trainer (`step2/train.py`) `[Done]`:**
  `numpy.memmap`, BF16 + per-block `torch.compile` + fused AdamW, gradient accumulation, WSD schedule, atomic resumable `latest.pt` + BF16 `best.pt`, TensorBoard, KV-cached live previews.
  - 100-step TinyStories smoke test (`13.1M` tokens, ~7 min): **`30,565 BPE tok/s`**, `val_loss 10.995 → 4.1787` (`ppl 65.28`), live phase transition caught at step `55` (`gnorm 0.44 → 3.82`).
- **Step 2D — KV-Cached Streaming Sampler (`step2/sample.py`) `[Done]`:**
  Loads BF16 `best.pt` (`712.7 MB` SSD → `614.5 MB` tied VRAM → **`661.5–666.6 MB` / `0.65 GB`** peak with 4:1 GQA KV-cache, **~21–22× smaller** than training) with UTF-8-safe streaming at **`52.8–54.5 BPE tok/s`** (`temp`, `top_k`, `top_p`).
- **Step 2E — Automated Sanity & Regression Tests (`step2/test_sanity.py`) `[Done]`:**
  5/5 CUDA tests passed (tied embeddings `data_ptr`, KV-cache equivalence `max_abs_diff = 2.38e-07`, per-block compile + AdamW resume round-trip with `0` `_orig_mod` keys, 4 `uint16` shards verified, `best.pt` smoke load).

---

### Step 3 — 18,000-Step General-Knowledge Pretraining on FineWeb-Edu (`~2.34B` Tokens) `[97% Complete]`
- **Step 3A — FineWeb-Edu 2.5B BPE Shards `[Done]`:**
  Streamed `2,500,000,000` train tokens (`4,768.4 MB`, `2.42M` docs, `4.60` chars/tok) + `5,000,000` val tokens (`9.5 MB`) in `399.2s` (`6.33M tok/s`).
- **Step 3B — 18,000-Step Pretraining (`step2/checkpoints/fineweb_322m/`) `[Running — Step 17,460 / 18,000]`:**
  - **Steps 1 → 8,500:** `micro_batch=8 × grad_accum=16` (`131,072 tok/step`, `13.33 / 13.66 GB` PyTorch, `14,422 MiB` `nvidia-smi`, `~30,500 tok/s`).
  - **Steps 8,501 → 18,000 (active):** upgraded to `micro_batch=9 × grad_accum=14` (`129,024 tok/step`, **`14.19 / 14.51 GB`** PyTorch, **`15,288 MiB`** `nvidia-smi`, **`~30,705–30,712 tok/s`**) via `TrainingScripts/05_step3_fineweb_322m_mb9_15k.sh` — ran cleanly overnight with zero OOMs or instability!
  - **WSD Cosine Cooldown (Steps 16,200 → 18,000):** `lr` smoothly decaying `6.00e-04 → 6.00e-05`; `val_loss` broke through **`3.0979` (`ppl 22.15`)** at step `17,000` (`2,210.7M` tokens seen, new `best.pt` saved), with `train_loss` dropping below `3.0` (`2.919–2.945`) at step `17,460` (~38 min left!).

### Training Launchers (`TrainingScripts/`) `[Done]`
All verified training and benchmark presets are organized in `TrainingScripts/`:
- `00_step2_vram_preflight.sh` — 3-step VRAM/speed preflight (`step2/model.py`)
- `01_step1_tiny_shakespeare.sh` — Step 1 TinyShakespeare (`10.75M`)
- `02_step2_tinystories_smoke_100.sh` / `03_step2_tinystories_resume_2000.sh` — Step 2 TinyStories
- `04_step3_fineweb_322m_mb8_14k.sh` — FineWeb-Edu `322M` (`~14.4 GiB`, `mb=8 × accum=16`)
- `05_step3_fineweb_322m_mb9_15k.sh` — FineWeb-Edu `322M` (`~15.3 GiB`, `mb=9 × accum=14`)
- `06_step3_fineweb_322m_mb4_10k.sh` — FineWeb-Edu `322M` (`~9.8 GiB`, `mb=4 × accum=32`, dual-monitor friendly)
- `07_step3_fineweb_322m_mb16_ckpt_8k.sh` — FineWeb-Edu `322M` (`~8.0 GiB`, `mb=16 × accum=8 --grad-ckpt`)

### Step 4 — Post-Training: Instruction / Chat SFT & Custom Domain Adaptation `[Planned]`
- Fine-tune the finished 18,000-step `fineweb_322m/best.pt` base model on instruction/chat data (SFT) so it answers questions & follows instructions, and/or adapt it on custom documents.
