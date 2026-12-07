# Lab Evidence — RTX 5070 Ti Runs & Measurements (`SymonModelTraining`)

Observed hardware numbers, VRAM proofs, and verified results from running PyTorch on an **NVIDIA GeForce RTX 5070 Ti (16,303 MiB VRAM)** on Linux (`PyTorch 2.15.0+cu132`, `CUDA 13.4` driver, `Triton 3.9.0`).

---

## 1. Raw VRAM Proof (`4096 × 4096` BF16 Matmul)

One-line test creating a BF16 matrix on CUDA and multiplying it by itself (`y = x @ x`):
- `x`: `4096 × 4096 × 2 bytes (BF16)` = **32.0 MB**
- `y = x @ x`: `4096 × 4096 × 2 bytes (BF16)` = **32.0 MB**
- **Measured `torch.cuda.memory_allocated()`:** **64.0 MB** (exact to 0.1 MB)

**Takeaway:** "Loading a model onto a GPU" is literally allocating numeric tensors in VRAM and running matrix multiplications on them.

---

## 2. Live `nvidia-smi` Capture During Tiny Transformer Training

```text
PID 40606  |  Type: C  |  python  |  2206MiB
GPU-Util: 100%  |  Pwr: 292W / 330W  |  Temp: 84C  |  Fan: 85%  |  VRAM: 3515MiB / 16303MiB
```

- **`Type: C` vs `Type: G`:** Desktop apps (`Xorg`, `kwin_x11`, `plasmashell`, IDE) run as **`G` (Graphics)**. PyTorch training runs as **`C` (CUDA Compute)** driving Tensor Cores at **100%**.
- **VRAM stacking:** `~1,309 MiB` (desktop) + `2,206 MiB` (`python`) = **`3,515 MiB`**.

---

## 3. Tiny Transformer (`10.75M` · `train/train_tiny.py` & `sample/sample_tiny.py`)

Trained a **10.75M-parameter** decoder-only Transformer (`D_MODEL=384`, `N_HEADS=6`, `N_LAYERS=6`, `CONTEXT_LEN=256`, `BATCH_SIZE=64`) on `data/tiny_shakespeare/tiny_shakespeare.txt`:
- **Exact 41.0 MB weight round-trip:** `10,745,088 × 4 bytes (FP32)` = `41.0 MB` in RAM → `41.0 MB` in VRAM → `41.0 MB` on SSD (`checkpoints/tiny_transformer/best.pt`).

### Why 41 MB of Weights Became 1,639 MB PyTorch / 2,206 MiB `nvidia-smi`
| Memory Bucket | Size | Notes |
| :--- | ---: | :--- |
| Model weights (FP32) | `41 MB` | Static model parameters |
| Gradients (FP32) | `41 MB` | Computed during `loss.backward()` |
| AdamW states (`m` + `v`, FP32) | `82 MB` | Lazily allocated on first `optimizer.step()` (`1,556 → 1,639 MB`) |
| Activations (`batch 64 × ctx 256 × 6L`) | `~1,475 MB` | Saved forward intermediates — #1 training VRAM driver |
| **PyTorch peak allocated** | **`1,639 MB`** | `1,602 MB` with `torch.compile` |
| CUDA context + PyTorch caching pool | `~567 MB` | Process overhead visible in `nvidia-smi` |
| **Total `python` process (`nvidia-smi`)** | **`2,206 MiB`** | `2,114 MiB` with `torch.compile` |

### Uncompiled vs. Compiled (`torch.compile` + Fused AdamW, 2,500 Steps) & Inference
| Metric | Run 1 (Uncompiled, 600 steps) | Run 2 (`torch.compile`, 2,500 steps) | Inference (`sample.py`) |
| :--- | ---: | ---: | ---: |
| Throughput | `~685,000 chars/s` | **`~830,000–846,000 chars/s`** (`+22%`) | Interactive |
| PyTorch peak VRAM | `1,639 MB` | `1,602 MB` | **`96.0 MB`** (**17× less**) |
| `nvidia-smi` VRAM | `2,206 MiB` | `2,114 MiB` (`298W`, `75°C`) | — |
| Best `val_loss` | `1.956` (step 600) | **`1.493` (step 2,250)** *(caught overfit at 2,500: `train 1.306 / val 1.495`)* | Loaded step `2,250` |

---

## 4. Tokenized `uint16` BPE Shards (`data/`)

| Shard | Tokens | Documents | Chars/Tok | Size on SSD | Build Time |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `data/tinystories/train.bin` | `473,992,006` | `2,119,489` | `4.01` | `904.1 MB` | `93.7s` (`5.27M tok/s`) |
| `data/tinystories/val.bin` | `4,765,918` | `21,990` | `4.01` | `9.1 MB` | — |
| `data/fineweb-edu/train.bin` | `2,500,000,000` | `2,421,760` | `4.60` | `4,768.4 MB` | `399.2s` (`6.33M tok/s`) |
| `data/fineweb-edu/val.bin` | `5,000,000` | `5,120` | `4.60` | `9.5 MB` | — |

*(Note: HF streaming's background prefetch thread can trigger a harmless teardown `exit 134` after `.bin` files are already flushed and closed — always run `prepare_data.py` and `train.py` as separate commands rather than chaining with `&&`.)*

---

## 5. Headless RTX 5070 Ti Workstation Upgrade (`scripts/gpu-display-mode.sh`)

Moved X11 (`99-amd-compute-mode.conf`) and Mesa OpenGL (`__GLX_VENDOR_LIBRARY_NAME=mesa`) onto the secondary AMD Radeon R5 340 (`PCI:2:0:0`) with zero cables unplugged:

| Metric | Normal Mode (NVIDIA Primary) | Compute Mode (AMD Display) | Delta |
| :--- | ---: | ---: | :--- |
| RTX 5070 Ti idle VRAM | `1,413 MiB / 16,303 MiB` | **`18 MiB / 16,303 MiB`** | **+1,395 MiB (~1.36 GB) reclaimed** |
| Idle power / temp | `21 W` / `55°C` | **`4–5 W` / `40–46°C`** (`P8`) | Whisper-quiet idle |
| Desktop GPU processes on 5070 Ti | 31 `G` processes | **`No running processes found`** | 100% dedicated CUDA compute |

---

## 6. Modern 322M Full Speed & VRAM Sweep (`ctx=1024`, Headless RTX 5070 Ti)

Exact parameters: **`322,097,152`** (`1.20 GB` FP32 weights in VRAM; `4.80 GB` static FP32 weights + grads + AdamW `m`/`v`).

### Preflight Benchmarks (`model/model_322m.py`) & Live `train/train_322m.py` Measurements
| Config | `grad_ckpt` | `ce_chunk` | `compile` | `model.py` Alloc / Res | `train.py` Alloc / Res | `nvidia-smi` | Steady Speed | Verdict |
| :--- | :---: | ---: | :---: | :---: | :---: | :---: | ---: | :--- |
| `mb=8` baseline | On | `256` | Off | `5.51 / 5.85 GB` | — | — | `17,822 tok/s` | Baseline PASS |
| `mb=16` whole-compile | On | `256` | Whole | `13.76 GB` / OOM | — | — | — | Caught chunk-unroll OOM |
| `mb=16`, `accum=8` | On | `2048` | Per-block | `6.44 / 7.24 GB` | `~7.6 / 8.0 GB` | `~8.0 GiB` | `24,438 tok/s` | Low-VRAM preset (`+37%`) |
| `mb=4`, `accum=32` | Off | `2048` | Per-block | `8.70 / 9.03 GB` | `~9.9 / 10.2 GB` | `~9.8 GiB` | `27,727 tok/s` | Dual-monitor preset (`+56%`) |
| `mb=8`, `accum=16` | Off | `2048` | Per-block | `12.13 / 12.42 GB` | `13.33 / 13.66 GB` | `14,422 MiB` | `30,500–30,565 tok/s` | Standard headless preset |
| **`mb=9`, `accum=14`** | **Off** | **`2048`** | **Per-block** | **`12.99 / 13.29 GB`** | **`14.19 / 14.51 GB`** | **`15,288 MiB`** | **`30,705–30,809 tok/s`** | **Max-VRAM Winner (`+72%`!)** |
| `mb=10` preflight | Off | `2048` | Per-block | `13.85 / 14.13 GB` | `~15.05 / 15.37 GB`* | `~16.15 GiB`* | `30,011 tok/s` | Preflight PASS; OOM edge in `train.py` |

**Key VRAM discovery proved live:**
- Each uncheckpointed `1,024`-token sequence adds **`+0.86 GB`** (`12.13 → 12.99 → 13.85 GB` for `mb = 8 → 9 → 10`).
- `train.py` adds an exact **`+1.20 GB`** above `model.py`'s single-step preflight (`12.13 → 13.33 GB` at `mb=8`, `12.99 → 14.19 GB` at `mb=9`) because during gradient-accumulation micro-steps `2..N`, the `1.20 GB` FP32 gradient tensor from micro-step 1 remains resident in VRAM alongside the forward activations.
- Therefore **`mb=9 × accum=14`** (`14.19 / 14.51 GB` PyTorch, `15,288 MiB` `nvidia-smi`, `~1.0 GiB` safety margin below `16,303 MiB`) is the practical max-VRAM sweet spot on this 16 GB RTX 5070 Ti.

---

## 7. TinyStories Smoke Run, KV-Cached Inference & Sanity Suite

- **TinyStories 100-step smoke test (`13.1M` tokens, ~7 min):** `30,565 tok/s`, `13.33 / 13.66 GB` PyTorch (`14,422 MiB` `nvidia-smi`, `277 W`, `67°C`).
  - **Live phase transition caught at step 55:** `gnorm` spiked `0.44 → 3.82` as attention/grammar circuits snapped in, dropping perplexity from **`253.95` (step 50) → `65.28` (step 100, `val_loss 4.1787`)**.
- **KV-cached streaming inference (`sample/sample_322m.py` on BF16 `best.pt`):**
  - `712.7 MB` on SSD → **`614.5 MB` (`0.60 GB`)** tied weights in VRAM → **`661.5–666.6 MB` (`0.65 GB`)** peak with 4:1 GQA KV-cache (**~21–22× smaller** than training!), streaming at **`52.8–54.5 BPE tok/s`**.
- **Automated CUDA Sanity Suite (`test_sanity/test_sanity.py`):** **5/5 PASSED** on CUDA (tied `data_ptr`, KV-cache `max_abs_diff = 2.38e-07`, compile+resume `0` `_orig_mod` keys, 4 `uint16` shards verified, `checkpoints/fineweb_322m/best.pt` load at step `17,000`, `val_loss = 3.0979`).

---

## 8. FineWeb-Edu 322M Pretraining — Verified Milestones (Steps 1 → 17,460 / 18,000)

Ran seamlessly across two batch presets with zero instability (`mb=8 × accum=16` for steps `1–8,500`, then upgraded to `mb=9 × accum=14` for steps `8,501–18,000`):

| Step | Tokens Seen | Preset (`mb × accum`) | `lr` | `val_loss` | Perplexity (`ppl`) | Speed | PyTorch VRAM | Note |
| ---: | ---: | :---: | :---: | ---: | ---: | ---: | :---: | :--- |
| `1` | `0.13M` | `8 × 16` | `2.00e-06` | — (`train 11.049`) | — | `22,185 tok/s` | `10.93 / 11.31 GB` | Random baseline `ln(50257)=10.82` |
| `500` | `65.5M` | `8 × 16` | `6.00e-04` | `4.5360` | `93.32` | `30,550 tok/s` | `13.33 / 13.66 GB` | Warmup complete (step 300) |
| `1,000` | `131.1M` | `8 × 16` | `6.00e-04` | `3.9475` | `51.80` | `30,560 tok/s` | `13.33 / 13.66 GB` | — |
| `3,000` | `393.2M` | `8 × 16` | `6.00e-04` | `3.5056` | `33.30` | `30,560 tok/s` | `13.33 / 13.66 GB` | — |
| `5,000` | `655.4M` | `8 × 16` | `6.00e-04` | `3.3471` | `28.42` | `30,560 tok/s` | `13.33 / 13.66 GB` | — |
| `7,000` | `917.5M` | `8 × 16` | `6.00e-04` | `3.2088` | `24.75` | `30,560 tok/s` | `13.33 / 13.66 GB` | Best `mb=8` checkpoint |
| `8,500` | `1,114.0M` | `8 × 16` | `6.00e-04` | `3.2265` | `25.19` | `30,450 tok/s` | `13.33 / 13.66 GB` | Switched to `mb=9 × accum=14` |
| `10,000` | `1,307.5M` | `9 × 14` | `6.00e-04` | `3.1921` | `24.34` | `30,689 tok/s` | `14.19 / 14.51 GB` | NEW BEST (`15,288 MiB` `smi`) |
| `12,500` | `1,630.1M` | `9 × 14` | `6.00e-04` | `3.1913` | `24.32` | `30,704 tok/s` | `14.19 / 14.51 GB` | NEW BEST |
| `13,500` | `1,759.1M` | `9 × 14` | `6.00e-04` | `3.1787` | `24.01` | `30,696 tok/s` | `14.19 / 14.51 GB` | NEW BEST |
| `14,000` | `1,823.6M` | `9 × 14` | `6.00e-04` | `3.1671` | `23.74` | `30,707 tok/s` | `14.19 / 14.51 GB` | NEW BEST |
| `16,000` | `2,081.7M` | `9 × 14` | `6.00e-04` | `3.1600` | `23.57` | `30,706 tok/s` | `14.19 / 14.51 GB` | Pre-cooldown plateau (`16,200` starts decay) |
| **`17,000`** | **`2,210.7M`** | **`9 × 14`** | **`3.77e-04`** | **`3.0979`** | **`22.15`** | **`30,709 tok/s`** | **`14.19 / 14.51 GB`** | **NEW BEST (`best.pt` saved) — WSD cooldown drop!** |
| `17,460` | `2,270.1M` | `9 × 14` | `1.71e-04` | *(logged `train 2.945`)* | — | `30,686 tok/s` | `14.19 / 14.51 GB` | Ready to resume final 1,000 cooldown steps (`17k → 18k`) |
