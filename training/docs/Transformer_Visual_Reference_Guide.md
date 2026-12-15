# Transformer Visual Reference Guide (`SymonModelTraining`)

> Plain-English intuition, architecture diagrams, VRAM & scaling math, `*.pt` checkpoint anatomy, verified RTX 5070 Ti lab numbers (FineWeb-Edu 322M through step `17,460 / 18,000` at `micro_batch=9`, `15,288 MiB`, `30.7k tok/s`), and the complete 56-entry Master Index.
>
> To regenerate the illustrated 11-page PDF with live charts from `runs/fineweb_322m.log`, run:
> ```bash
> python3 scripts/build_visual_guide_pdf.py
> ```

---

## 1. The 5-Stage Hardware & Data Pipeline

```mermaid
flowchart LR
    SSD["1. NVMe SSD\ntiny_shakespeare.txt (1.1 MB)\ntrain.bin (4.77 GB)"] --> RAM["2. System RAM\nnumpy.memmap\n0 RAM spike (uint16)"]
    RAM --> PCIE["3. PCIe Bus\npin_memory()\nnon_blocking=True"]
    PCIE --> GPU["4. RTX 5070 Ti (16 GB)\nBF16 + Triton + GQA\n14.51 GB @ 30.7k tok/s"]
    GPU --> CKPT["5. Checkpoints on SSD\nbest.pt (713 MB BF16)\nlatest.pt (3.7 GB full)"]
```

### Tiny Transformer (`10.75M`) vs. Modern 322M Transformer — Side-by-Side Scorecard

| Component / Knob | Plain-English Role | Tiny Transformer (`train/train_tiny.py`) | Modern 322M (`model/model_322m.py`) | Why It Changed |
| :--- | :--- | :--- | :--- | :--- |
| **Parameters** | Total learnable weights | `10,745,088` (~`10.75M`) | `322,097,152` (~`322.10M`) | 30× larger real language model |
| **Tokenizer & Vocab** | How text splits into IDs | Char-level (`65` chars) | GPT-2 BPE (`50,257` → `50,304`) | ~4.6× denser tokens; padded ×128 |
| **`D_MODEL` (width)** | Columns per token vector | `384` | `1,024` | 2.67× wider (~7.1× params/block) |
| **`N_LAYERS` (depth)** | Stacked thinking blocks | `6` | `24` | 4× deeper reasoning stack |
| **`N_HEADS` / KV** | Parallel attention lanes | `6` heads (`head_dim=64`) | `16` Q / `4` KV (`4:1` GQA, `dim=64`) | 4× smaller inference KV-cache |
| **`CONTEXT_LEN`** | Lookback window | `256` chars (~45 words) | `1,024` BPE (~750–800 words) | 17× more English text per window |
| **Position Method** | Word order encoding | `pos_emb` (learned table) | **RoPE** (`rope_theta=10,000.0`) | 0 params + relative distance math |
| **MLP / FFN** | Per-token thinking layer | 2-matrix GELU (`4× = 1,536`) | 3-matrix SwiGLU (`d_ff = 2,816`) | Better loss per parameter |
| **Batching** | Tokens / optimizer step | `BATCH_SIZE=64` (`16,384` tok) | `mb=8×16` (`131k`) → **`mb=9×14`** (`129k`) | Fits 16 GB VRAM + smooth updates |
| **Speed (compiled)** | Steady-state throughput | `830k–846k chars/s` | `30.5k` (`mb=8`) → **`30.7k BPE tok/s`** (`mb=9`) | ~141k chars/s at 30× model size |
| **Training VRAM** | Peak GPU memory | `1.60 GB` PyTorch (`2.11 GiB` `smi`) | `13.66 GB` (`mb=8`) / **`14.51 GB`** (`mb=9`, `15,288 MiB` `smi`) | Cleanly under `14.8 GB` PyTorch guard |
| **Inference VRAM** | `eval()` + `torch.no_grad()` | `96.0 MB` (**17× smaller**) | `661.5–666.6 MB` / `0.65 GB` (**21–22× smaller**) | No grads, AdamW, or activations |

---

## 2. Geometry: Columns, Rows, Context & Where `N_HEADS` Comes From

- **`D_MODEL` = Columns:** Each token is represented by a row of `D_MODEL` numbers (`384` in Tiny 10.75M, `1,024` in Modern 322M).
- **`N_LAYERS` = Rows / Depth:** The token grid passes upward through `N_LAYERS` stacked Attention+MLP blocks (`6` in Tiny 10.75M, `24` in Modern 322M).
- **`CONTEXT_LEN` = Window (`256` vs. `1,024`):**
  - `train/train_tiny.py` uses `CONTEXT_LEN = 256` because it reads 1 *letter* at a time on 1.1 MB TinyShakespeare (~45 words, trains in ~30s).
  - `config/config_322m.py` uses `context_len = 1024` BPE subwords (~750–800 English words). It doesn't *have* to be 1,024 — it is a memory/speed knob because attention scales as $O(T^2)$.
- **Where `N_HEADS` comes from:** `N_HEADS` does **not** add columns or parameters — it **slices `D_MODEL` vertically** into parallel 64-wide specialist spotlights (`q.view(B, T, n_heads, head_dim)`). Because `head_dim = 64` aligns cleanly with GPU Tensor Cores:
  - **Tiny 10.75M:** `384 ÷ 64 = 6` heads
  - **Modern 322M:** `1,024 ÷ 64 = 16` Query heads sharing `4` Key/Value heads (**4:1 GQA**)

---

## 3. Inside `self.qkv` (→ GQA) & `pos_emb` (→ RoPE)

```mermaid
flowchart LR
    X["Input x\n(B, T, 384)"] --> QKV["self.qkv(x)\nnn.Linear(384 -> 1152)\n1 fused matmul"]
    QKV --> Q["Query (Q)\nWhat I search for"]
    QKV --> K["Key (K)\nLabel I hold"]
    QKV --> V["Value (V)\nInfo if matched"]
    Q --> SDPA["Fused SDPA (FlashAttn)\nsoftmax(QK^T / sqrt(64)) * V\nis_causal=True (no peeking ahead)"]
    K --> SDPA
    V --> SDPA
    SDPA --> OUT["out_proj\nStitch 6 heads -> (B, T, 384)"]
```

- **Modern 322M GQA upgrade (`model/model_322m.py`):** Splits `self.qkv` into `wq` (`1024 → 1024`, 16 heads) and skinny `wk`, `wv` (`1024 → 256`, 4 KV heads), adds **QK-Norm** (`q_norm`/`k_norm`), and rotates `Q` and `K` with **RoPE** (`rope_theta = 10,000.0`, 0 learned params, relative distance `i − j`) instead of Tiny Transformer's learned `pos_emb` table (`256 × 384 = 98,304` params).

---

## 4. Parameter Scaling Math

$$\text{Per Standard Block} \approx 12 d_{\text{model}}^2 \qquad (\text{Attention } 4d^2 + \text{MLP } 8d^2)$$

- **Baseline (`6` layers, `d = 384`):** $6 \times 12 \times 384^2 \approx 10.6\text{M}$ (**`10,745,088`** actual = `41.0 MB` FP32)
- **Double `N_LAYERS` (`6 → 12`):** **2×** params (`~21.4M`, linear in $L$)
- **Double `D_MODEL` (`384 → 768`):** **4×** params (`~42.7M`, quadratic in $d^2$)
- **`24` layers, `d = 1024`, `vocab = 50k` (untied MHA):** **~353M**
- **Modern 322M Actual (`24L, d = 1024, vocab = 50,304`, Tied + 4:1 GQA + SwiGLU):** **`322,097,152`** (`1.20 GB` FP32 / `614.5 MB` BF16)

---

## 5. Batch Size, Gradient Accumulation & Verified RTX 5070 Ti Sweep

Measured live on your headless RTX 5070 Ti (`16,303 MiB`, `15.54 GB` PyTorch):
- Static FP32 state = **`4.80 GB`**; each uncheckpointed `1,024`-token sequence adds **`+0.86 GB`**; gradient accumulation adds **`+1.20 GB`** in `train.py` (persistent gradient buffer on micro-steps `2..N`).

| Preset (`training_scripts/fineweb_322m/`) | `grad_ckpt` | `model_322m` Res | `train_322m` Alloc / Res | `nvidia-smi` | Throughput | Notes |
| :--- | :---: | :---: | :---: | :---: | ---: | :--- |
| `mb=16 × accum=8` (`train_mb16_ckpt_8k.sh`) | On | `7.24 GB` | `~7.6 / 8.0 GB` | `~8.0 GiB` | `24,438 tok/s` | Low-VRAM preset (`~8 GB` free) |
| `mb=4 × accum=32` (`train_mb4_10k.sh`) | Off | `9.03 GB` | `~9.9 / 10.2 GB` | `~9.8 GiB` | `27,727 tok/s` | Dual-monitor friendly |
| `mb=8 × accum=16` (`train_mb8_14k.sh`) | Off | `12.42 GB` | `13.33 / 13.66 GB` | `14,422 MiB` | `30,500–30,565 tok/s` | Standard headless preset |
| **`mb=9 × accum=14` (`train_mb9_15k.sh`)** | **Off** | **`13.29 GB`** | **`14.19 / 14.51 GB`** | **`15,288 MiB`** | **`30,705–30,809 tok/s`** | **Max-VRAM Winner (ran overnight!)** |
| `mb=10` preflight (`common/vram_preflight.sh 10`) | Off | `14.13 GB` | `~15.05 / 15.37 GB`* | `~16.15 GiB`* | `30,011 tok/s` | Preflight only; too close to OOM in `train.py` |

---

## 6. Inside Every `*.pt` Checkpoint File (Summary)

Full deep-dive in [`CHECKPOINTS_PT_GUIDE.md`](CHECKPOINTS_PT_GUIDE.md):

| Checkpoint | Precision | SSD Size | Loaded GPU VRAM | Purpose & Key Contents |
| :--- | :---: | ---: | ---: | :--- |
| `checkpoints/tiny_transformer/best.pt` | FP32 | `41.0 MB` | `41.0 MB` (`96 MB` peak) | Lowest `val_loss` (`1.493`, step `2,250`) + `65`-char vocab + `config` |
| `checkpoints/tiny_transformer/latest.pt` | FP32 + AdamW | `41–123 MB` | — | Most recent step weights + FP32 AdamW `m`/`v` (`+82 MB` on fresh runs) |
| `checkpoints/tinystories_322m/best.pt` | BF16 | `~713 MB` | `614.5 MB` (`0.65 GB` peak) | Tied BF16 weights (`0` `_orig_mod.` keys) + `model_config` for `sample.py` |
| `checkpoints/tinystories_322m/latest.pt` | FP32 + AdamW | `~3.7 GB` | `~3.60 GB` | FP32 master weights (`1.20 GiB`) + AdamW `m`/`v` (`2.40 GiB`) for `--resume` |
| `checkpoints/fineweb_322m/best.pt` | BF16 | `~713 MB` | `614.5 MB` (`0.65 GB` peak) | Best FineWeb-Edu weights (`step 17,000`, `val_loss 3.0979`, `ppl 22.15`) |
| `checkpoints/fineweb_322m/latest.pt` | FP32 + AdamW | `~3.7 GB` | `~3.60 GB` | Resumable FP32 + AdamW state at step `17,000` (works with all 4 VRAM presets) |

---

## 7. Complete Master Index (`Tech Name | Common Name | Function | Variable / API | Current Value`)

### A. Architecture & Shape Hyperparameters
| Tech Name | Common Name | Function / What It Does | Variable / API | Value (`Tiny 10.75M` → `Modern 322M`) |
| :--- | :--- | :--- | :--- | :--- |
| Model Dimension | Token width / columns | Features describing each token; scales params as `d²`. | `D_MODEL` / `d_model` | `384` → `1,024` |
| Layer Depth | Rows / stacked blocks | Stacked Attention+MLP blocks; scales params linearly (`×L`). | `N_LAYERS` / `n_layers` | `6` → `24` |
| Attention Heads | Parallel spotlights | Slices `d_model` into 64-wide lanes; adds 0 params. | `N_HEADS` / `n_heads` | `6` → `16` (Query heads) |
| KV Heads (GQA) | Shared memory heads | Fewer Key/Value heads shared by Q groups; shrinks KV-cache 4×. | `n_kv_heads` | `6` (MHA) → `4` (4:1 GQA) |
| Head Dimension | Lane width | `d_model ÷ n_heads`; `64` aligns cleanly with Tensor Cores. | `head_dim` | `64` → `64` |
| Context Length | Memory window | Max past tokens visible at once; drives `O(T²)` attention & VRAM. | `CONTEXT_LEN` / `context_len` | `256` chars → `1,024` BPE |
| Feed-Forward Width | MLP hidden width | Inner width of each block's thinking layer (~2/3 of params). | `4*D_MODEL` / `d_ff` | `1,536` → `2,816` (SwiGLU) |
| Vocabulary Size | Dictionary size | Unique token IDs; padded to multiple of 128 for Tensor Cores. | `vocab_size` | `65` → `50,304` (`50,257` real) |
| Dropout Rate | Random neuron mute | Regularizes tiny datasets; `0.0` on multi-billion-token pretraining. | `DROPOUT` / `dropout` | `0.2` → `0.0` |
| RoPE Base Freq | Clock rotation base | Rotation wavelengths across feature pairs in RoPE. | `rope_theta` | N/A → `10,000.0` |
| QK-Norm | Query/Key stabilizer | Per-head RMSNorm on Q and K before attention prevents BF16 spikes. | `use_qk_norm` | `False` → `True` |
| Weight Tying | Shared input/output | Points `lm_head.weight` at `token_emb.weight`; saves `51.5M` params. | `lm_head.weight = token_emb.weight` | Enabled in both models |

### B. Core Neural Modules & Layers
| Tech Name | Common Name | Function / What It Does | Variable / API | Value (`Tiny 10.75M` → `Modern 322M`) |
| :--- | :--- | :--- | :--- | :--- |
| Token Embedding | Word-to-vector table | Maps token IDs `(B, T)` to dense vectors `(B, T, d_model)`. | `self.token_emb` | `(65, 384)` → `(50304, 1024)` |
| Learned Pos Emb | Seat-number table | Learned position vector added to slots `0..255` in Tiny 10.75M. | `self.pos_emb` | `(256, 384)` → replaced by RoPE |
| RoPE Buffers | Cos/Sin rotation tables | Non-trainable cos/sin tables rotating Q and K by position angle. | `rope_cos`, `rope_sin`, `apply_rope` | Modern 322M (`0` params) |
| Fused QKV Proj | 3-in-1 attention input | Single `Linear(d, 3d)` producing Q, K, V in one matmul. | `self.qkv` | `(384→1152)` → split in 322M |
| GQA Projections | Separate Q, K, V, Out | Full Q (`16H`), skinny K/V (`4H`), output mix `wo`. | `wq`, `wk`, `wv`, `wo` | `1024→1024` / `1024→256` |
| SDPA / FlashAttn | Fused causal attention | Hardware-fused `softmax(QKᵀ/√d)·V` with causal mask & GQA. | `F.scaled_dot_product_attention` | `is_causal=True`, `enable_gqa` |
| RMSNorm | Pre-norm stabilizer | Scales each token vector by RMS; faster than LayerNorm. | `norm1`, `norm2`, `final_norm` | Pre-norm in every block |
| GELU vs SwiGLU | MLP activation gate | 2-matrix GELU → 3-matrix `down_proj(SiLU(gate_proj)*up_proj)`. | `nn.GELU` / `SwiGLUMLP` | GELU → SwiGLU (3 mat) |
| KV-Cache | Fast decode memory | Stores past K & V during inference for `O(1)` decoding. | `kv_cache`, `use_cache=True` | 322M: `52.8–54.5 tok/s` |
| Clean State Dict | Portable weight export | Strips `_orig_mod.` prefixes from `torch.compile` before saving. | `raw_model` / `clean_state_dict()` | `0` `_orig_mod` keys verified |

### C. Data Pipeline & Tokenization
| Tech Name | Common Name | Function / What It Does | Variable / API | Value (`Tiny 10.75M` → `Modern 322M`) |
| :--- | :--- | :--- | :--- | :--- |
| CharTokenizer | 1-letter tokenizer | Maps every unique char in `tiny_shakespeare.txt` to `0..64`. | `CharTokenizer` | `65` chars (`1.1 MB` text) |
| BPE Tokenizer | Subword dictionary | Rust `tiktoken` GPT-2 tokenizer (~`4.0–4.6` chars/token). | `tiktoken.get_encoding('gpt2')` | `50,257` IDs (`EOT=50,256`) |
| `uint16` Shard | Packed token file | Stores token IDs as raw 2-byte unsigned ints (`0..65,535`). | `train.bin` / `val.bin` | `904 MB` TS \| `4.77 GB` FW-Edu |
| Memory Mapping | Zero-RAM file stream | Pages random windows straight from NVMe without loading RAM. | `numpy.memmap(..., mode='r')` | `2.5B` tokens, ~`0` RAM spike |
| Pinned Async Copy | Fast PCIe transfer | Pins CPU batch RAM & overlaps host→GPU transfer with CUDA. | `pin_memory().to(..., non_blocking)` | Used in 322M `get_batch()` |
| Next-Token Shift | Self-supervised target | Target `y` = input `x` shifted right by 1 token at every position. | `x[i:i+T]`, `y[i+1:i+T+1]` | Teaches `T` predictions/row |

### D. Batching, Optimization & Schedule
| Tech Name | Common Name | Function / What It Does | Variable / API | Value (`Tiny 10.75M` → `Modern 322M`) |
| :--- | :--- | :--- | :--- | :--- |
| Micro-Batch Size | Windows per GPU pass | Parallel sequences in VRAM simultaneously during fwd/bwd. | `BATCH_SIZE` / `micro_batch_size` | `64` → `8` / **`9`** |
| Grad Accumulation | Micro-steps per update | Micro-batches summed before 1 `optimizer.step()`. | `grad_accum_steps` | `1` → `16` / **`14`** |
| Effective Batch | Tokens per weight step | `micro_batch × grad_accum × context_len`. | `tokens_per_step` | `16,384` → `131,072` / **`129,024`** |
| Fused AdamW | Smart GPU optimizer | Momentum (`m`), variance (`v`), decoupled weight decay on 2D+ only. | `torch.optim.AdamW(..., fused=True)` | `betas=(0.9,0.95)`, `wd=0.1` |
| WSD Schedule | Warmup-Stable-Decay | Linear warmup → flat peak LR (resumable!) → cosine cooldown. | `get_wsd_lr()` | `300` warm / `1,800` decay / `18k` |
| Learning Rate | Weight step size | Peak and final cooldown step size. | `max_lr`, `min_lr` | `3e-4` → `6e-4..6e-5` |
| Gradient Clipping | Anti-spike seatbelt | Caps global L2 gradient norm to prevent weight explosions. | `clip_grad_norm_(..., grad_clip)` | `1.0` |
| Cross-Entropy & PPL | Surprise & branching | Loss = surprise; Perplexity = `e^loss` = effective word choices. | `F.cross_entropy` / `math.exp(val)` | Tiny: `1.493` \| 322M: **`3.0979` (`22.15`)** |
| Gradient Norm | Update magnitude | Tracks stability & phase transitions (`0.44→3.82` at TS step 55). | `grad_norm` (`gnorm`) | Steady `0.20–0.23` |

### E. Precision, Speed & Memory Engineering
| Tech Name | Common Name | Function / What It Does | Variable / API | Value (`Tiny 10.75M` → `Modern 322M`) |
| :--- | :--- | :--- | :--- | :--- |
| BF16 Autocast | Half-size fast math | 16-bit Brain Float (8 exponent bits = FP32 range, half memory). | `torch.amp.autocast('cuda', bf16)` | Enabled in both models |
| TF32 Matmul Mode | Fast FP32 Tensor Cores | 19-bit TensorFloat-32 precision for remaining FP32 matmuls. | `backends.cuda.matmul.allow_tf32` | `True` |
| Triton Compilation | GPU kernel fusion | Compiles ops into fused CUDA/Triton kernels (`+22%` / `+66–72%`). | `USE_COMPILE` / `compile_blocks()` | `True` (per-block in 322M) |
| Activation Ckpting | Recompute to save VRAM | Discards forward activations & recomputes in backward (`~8 GiB`). | `use_grad_checkpoint` (`--grad-ckpt`) | `False` (`True` in `train_mb16_ckpt_8k.sh`) |
| Chunked Cross-Ent | Anti-logits-spike loss | Computes CE in 2,048-token slices (saves `>1.5 GB` VRAM). | `ce_chunk_size` / `_chunked_ce_loss` | `2,048` tokens |
| Expandable Alloc | Anti-fragmentation | Grows CUDA allocator segments cleanly without OOM gaps. | `PYTORCH_CUDA_ALLOC_CONF` | `expandable_segments:True` |
| VRAM Safety Guard | Auto-abort ceiling | Halts on step 1 if PyTorch reserved VRAM exceeds cap. | `max_vram_gb` | `14.8 GB` (card: `15.54 GB`) |
| No-Grad Inference | Read-only fast mode | Disables autograd graph + dropout during eval & generation. | `torch.no_grad()` + `model.eval()` | Tiny: `96 MB` \| 322M: `0.65 GB` |

### F. Hardware, Telemetry, Checkpoints & Launchers
| Tech Name | Common Name | Function / What It Does | Variable / API | Value (`Tiny 10.75M` → `Modern 322M`) |
| :--- | :--- | :--- | :--- | :--- |
| CUDA Compute Test | `32 MB` tensor proof | `4096×4096` BF16 `x` (`32 MB`) + `y=x@x` (`32 MB`) = `64.0 MB`. | `torch.randn(..., device='cuda')` | `64.0 MB` verified |
| GPU Telemetry | Live VRAM meter | Active tensors vs. peak high-water mark after GPU sync. | `memory_allocated` / `max_memory_*` | Tiny: `1.60 GB` \| 322M: `13.66` / **`14.51 GB`** |
| CUDA Sync Barrier | Wait for GPU queue | Waits for async CUDA kernels before measuring time/VRAM. | `torch.cuda.synchronize()` | Every step & `vram_mb()` |
| `nvidia-smi` Type C/G | Compute vs Graphics | `C` = PyTorch CUDA; `G` = desktop GUI windows. | `watch -n 0.5 nvidia-smi` | Tiny: `2,114 MiB` \| 322M: `14,422` / **`15,288 MiB`** |
| Headless GPU Mode | AMD-only display mode | Moves X11 + Mesa to AMD R5 340 (`1,413 → 18 MiB` idle on 5070 Ti). | `scripts/gpu-display-mode.sh` | `+1.36 GB` reclaimed (`30.7k/s`) |
| Resumable Ckpt | Full pause/resume save | Atomic FP32 weights + AdamW states + step + `tokens_seen`. | `checkpoints/*/latest.pt` (`--resume`) | `123 MB` Tiny \| `3.7 GB` 322M |
| Best Inference Ckpt | Lightweight chat weights | Weights saved on every `val_loss` record (`step 17,000` FW-Edu). | `checkpoints/*/best.pt` | `41 MB` Tiny \| `713 MB` SSD (`614.5 MB` VRAM) |
| Run Summary JSON | Reproducibility record | Final step, tokens, `best_val_loss`, VRAM, GPU/driver/torch versions. | `run_summary.json` | Updated on clean exit |
| TensorBoard Logs | Live web dashboard | Streams loss, LR, gnorm, tok/s, and VRAM scalars. | `SummaryWriter` (`runs/`) | `tensorboard --logdir runs` |
| Sleep Inhibit | Keep PC awake | Prevents Linux auto-suspend during overnight runs. | `systemd-inhibit --what=sleep` | Built into `training_scripts/` |
| Training Launchers | Ready-to-run presets | Mirrored `.sh` folders (`common`, `tiny_transformer`, `tinystories_322m`, `fineweb_322m`). | `training_scripts/*/*.sh` | 12 scripts (`8k` / `10k` / `14k` / `15k`) |
