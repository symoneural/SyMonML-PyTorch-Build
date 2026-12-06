# Lab Evidence — RTX 5070 Ti Runs & Measurements

Observed hardware numbers, VRAM proofs, and results from running PyTorch on an **NVIDIA GeForce RTX 5070 Ti (16,303 MiB VRAM)** on Linux (`PyTorch 2.15.0+cu132`, `CUDA 13.4` driver, `Triton 3.9.0`).

---

## 1. Raw VRAM Proof (`4096 × 4096` BF16 Matmul)

One-line test creating a BF16 matrix on CUDA and multiplying it by itself (`y = x @ x`):

- `x`: `4096 × 4096 × 2 bytes (BF16)` = **32.0 MB**
- `y = x @ x`: `4096 × 4096 × 2 bytes (BF16)` = **32.0 MB**
- **Measured `torch.cuda.memory_allocated()`:** **64.0 MB** (exact to 0.1 MB)

**Takeaway:** "Loading a model onto a GPU" is literally allocating numeric tensors in VRAM and running matrix multiplications on them.

---

## 2. Live `nvidia-smi` Capture During Step 1 Training

```text
PID 40606  |  Type: C  |  python  |  2206MiB
GPU-Util: 100%  |  Pwr: 292W / 330W  |  Temp: 84C  |  Fan: 85%  |  VRAM: 3515MiB / 16303MiB
```

Key observations:
- **`Type: C` vs `Type: G`:** Desktop apps (`Xorg`, `kwin_x11`, `plasmashell`, `antigravity-ide`) run as **`G` (Graphics)**. The PyTorch training script runs as **`C` (CUDA Compute)**, driving the Tensor Cores at **100% utilization**.
- **VRAM stacking:** `~1,309 MiB` (KDE desktop + IDE) + `2,206 MiB` (`python` training process) = **`3,515 MiB`** total card usage.
- **Thermal note for long runs:** At `292W`, the GPU reached `84°C` / `85%` fan. For multi-hour Step 2 runs, optionally power-limit the card (e.g., `sudo nvidia-smi -pl 250`) to run cooler and quieter with minimal throughput loss.

---

## 3. Step 1 Training Run — `step1_tiny_transformer.py`

Trained a **10.75M-parameter** decoder-only Transformer (`D_MODEL=384`, `N_HEADS=6`, `N_LAYERS=6`, `CONTEXT_LEN=256`, `BATCH_SIZE=64`) from scratch on TinyShakespeare in **~14 seconds** at **~685,000 tokens/sec**.

### Exact 41.0 MB Weight Round Trip
- `10,745,088 parameters × 4 bytes (FP32)` = **41.0 MB** in System RAM
- `model.to("cuda")` → **41.0 MB** in GPU VRAM
- `torch.save(...)` → **41.0 MB** on SSD (`checkpoints/step1_tiny_transformer.pt`)

### Why 41 MB of Weights Became 1,639 MB (PyTorch) / 2,206 MiB (`nvidia-smi`)
| Memory Bucket | Size | Notes |
| :--- | ---: | :--- |
| Model weights (FP32) | `41 MB` | Static model parameters |
| Gradients (FP32) | `41 MB` | Computed during `loss.backward()` |
| AdamW states (`m` + `v`, FP32) | `82 MB` | Peak jumped `1556 MB → 1639 MB` (`+83 MB`) after the first `optimizer.step()` lazily allocated momentum buffers |
| Activations (`batch 64 × ctx 256 × 6 layers`) | `~1,475 MB` | Saved forward intermediates — the #1 VRAM driver during training |
| **PyTorch peak allocated** | **`1,639 MB`** | Reported by `torch.cuda.max_memory_allocated()` |
| CUDA context + PyTorch caching pool | `~567 MB` | Extra process overhead visible in `nvidia-smi` |
| **Total `python` process in `nvidia-smi`** | **`2,206 MiB`** | Matches live GPU capture |

### Learning Proof (Loss & Generation)
- Random uniform guessing across 65 characters has theoretical cross-entropy loss $\ln(65) \approx 4.17$.
- **Step 1:** `train_loss = 4.324`, `val_loss = 4.241` → pure random gibberish.
- **Step 600 (~14s):** `train_loss = 1.913`, `val_loss = 1.956` → invented play formatting (`DUKE VINCENTIO:`, colons, blank lines) and recognizable English words (`on this to have`, `now our`, `As way comes`).

---

## 4. Step 1F Standalone Inference Run — `sample.py`

Loaded `checkpoints/step1_tiny_transformer.pt` from SSD into System RAM (`map_location="cpu"`), moved weights to GPU VRAM in `eval()` / `@torch.no_grad()` mode, and ran interactive prompts (`ROMEO:`, `JULIET:`, `KING:`, `First Citizen:`).

### Training vs. Inference VRAM (Measured Live)
| Phase | PyTorch VRAM | What's in VRAM |
| :--- | ---: | :--- |
| Before `model.to("cuda")` | `0.0 MB` | Weights still in System RAM |
| After `model.to("cuda")` | `41.0 MB` | Model weights only (`10.75M × 4 bytes`) |
| **Inference peak (`sample.py`)** | **`96.0 MB`** | Weights (`41 MB`) + single-prompt forward buffers (`~55 MB`) — **~17× less VRAM than training!** |
| Training peak (`step1_tiny_transformer.py`) | `1,639 MB` | Weights + gradients + AdamW states + batch-64 activations |

### Observed Standalone Output Excerpt (`KING:` prompt)
```text
KING:
Thid the wifell ave a sme Lond your padelf.

MENENIUS:
By, this that wak dess thou to a vatie die hat
And word me tuir thy, mabll deandy do stall.

QUEEN ELIZABETH:
And of gorlow, pay the and ombre?
```

**Takeaway:** With zero internet, zero UI framework, and zero training overhead, the 41 MB `.pt` file loads straight into VRAM and generates structured character dialogue in **96 MB**.

---

## 5. Step 1 Tweak Run — `torch.compile` + Fused AdamW + 2,500 Steps

Upgraded `step1_tiny_transformer.py` with `USE_COMPILE=True` (Triton 3.9 kernel fusion), `fused=True` AdamW, `DROPOUT=0.2`, `MAX_STEPS=2500`, and best-validation checkpointing.

### Baseline vs. Compiled Comparison (RTX 5070 Ti)
| Metric | Run 1 (Uncompiled, 600 steps) | Run 2 (`torch.compile`, 2,500 steps) | Delta |
| :--- | ---: | ---: | :--- |
| Steady-state throughput | `~685,000 tok/s` | **`~830,000–846,000 tok/s`** | **+22% faster** *(after ~11s step-1 Triton compile)* |
| PyTorch peak VRAM | `1,639 MB` | **`1,602 MB`** | **-37 MB** (fused ops drop temp buffers) |
| `nvidia-smi` `python` VRAM | `2,206 MiB` | **`2,114 MiB`** | **-92 MiB** (`298W`, `75°C`, `100%` util) |
| Best `val_loss` | `1.956` (step 600) | **`1.493` (step 2,250)** | Dramatic jump in English coherence |

### Textbook Overfitting Caught Live
- **Step 2,250:** `train_loss = 1.326` | `val_loss = 1.493` → **saved as best checkpoint** (`41.0 MB`).
- **Step 2,500:** `train_loss` kept falling (`1.306`), while `val_loss` ticked up (`1.495`) → skipped saving so `checkpoints/step1_tiny_transformer.pt` kept the better generalizing step-2,250 weights.

### Observed Sample Excerpt (Best Validation Checkpoint, Step 2,250)
```text
ROMEO:
But stand to the devil's rage to be needful stir,
To see the other's followers to Baptiston,
Ay, if I shall be not lived, such a chamber.

JULIET:
Why, Paris, let's friar, and we see him to summer of thine.

QUEEN MARGARET:
So thou hast thee, and reaedy me; and heaven thou shalt
```

*(Note: Triton printed a harmless warning about `TRITON_DEFAULT_FP_FUSION` defaulting to `1` in Triton 3.9.)*

### Upgraded Checkpoint Inference & Typo Probe (`sample.py` on Step 2,250)
- **Inference VRAM:** Still **`41.0 MB`** weights / **`96.0 MB`** peak (unchanged because model shape stayed identical!).
- **Learned play context:** Clean prompt `GLOUCESTER:` automatically triggered *Richard III* scene partners (`LADY ANNE:`, `QUEEN MARGARET:`, `KING EDWARD IV:`) and grammatical verse (`"I cannot bethink this lands in the blood"`).
- **Deliberate typo test (`LA ANn:`):** Did not crash — character-level attention locked onto the structural `:` cue to generate valid dialogue, while the corrupted spelling weakened the *Richard III* signal so the next speaker drifted to `DUKE VINCENTIO:` (*Measure for Measure*).

---

## 6. Step 2A Data Pipeline — TinyStories BPE Binary Shards

Ran `python step2/prepare_data.py --dataset tinystories` using `tiktoken` (`gpt2`, 50,257 vocab, `uint16` = 2 bytes/token) streaming directly from Hugging Face (`roneneldan/TinyStories`) via `datasets` (`5.2.0`):

| Shard | Tokens | Documents | Size on SSD |
| :--- | ---: | ---: | ---: |
| `step2/data/tinystories/train.bin` | `473,992,006` | `2,119,489` | `904.1 MB` |
| `step2/data/tinystories/val.bin` | `4,765,918` | `21,990` | `9.1 MB` |

- **BPE compression ratio:** **`4.01` characters per token** (~4.0× denser than Step 1's character tokenizer — so a `1,024`-token context now holds ~750–800 English words instead of 256 letters!).
- **Throughput:** ~5.27M tokens/sec (Rust multi-threaded `tiktoken`), **93.7 seconds** total.
- **Exact disk math:** `473,992,006 tokens × 2 bytes (uint16) = 947,984,012 bytes = 904.1 MB`!

---

## 7. Step 2B Preflight Benchmark — Modern 322.1M Model (`step2/model.py`)

Ran `python step2/model.py --micro-batch 8` (`24L, d=1024, 16Q/4KV GQA, RoPE, QK-Norm, SwiGLU d_ff=2816, ctx=1024, vocab=50,304`, `grad_ckpt=True`, `ce_chunk=256`, `compile=False`):

- **Exact parameters:** **`322,097,152`** (`322.10M`)
- **FP32 weights in VRAM:** `1.27 GB`
- **3-step BF16 + fused AdamW dry run:**
  - Peak allocated: **`5.51 GB`** | Reserved pool: **`5.85 GB`** (PASS — massive ~8–9 GB headroom still available under the 15 GB cap!)
  - Steady-state speed (uncompiled): **`17,822 BPE tok/s`** (~71,287 chars/s)

### Headless RTX 5070 Ti Workstation Upgrade (`scripts/gpu-display-mode.sh compute`)
Moved X11 (`99-amd-compute-mode.conf`, `AutoAddGPU "false"`, `BusID "PCI:2:0:0"`) and Mesa OpenGL (`__GLX_VENDOR_LIBRARY_NAME=mesa` in `/etc/environment`, removing `GBM_BACKEND=nvidia-drm`) onto the secondary **AMD Radeon R5 340** (`radeonsi`, `amdgpu`, `1920×1080`) with zero cables unplugged:

| Metric | Before (NVIDIA Primary) | After (AMD Compute Mode) | Delta |
| :--- | ---: | ---: | :--- |
| RTX 5070 Ti idle VRAM | `1,413 MiB / 16,303 MiB` | **`18 MiB / 16,303 MiB`** | **+1,395 MiB (~1.36 GB) reclaimed!** |
| RTX 5070 Ti idle power / temp | `21W` / `55°C` | **`5W` / `46°C`** (`P8`) | Whisper-quiet idle |
| Desktop GPU processes on 5070 Ti | 31 `G` processes | **`No running processes found`** | 100% dedicated CUDA compute |
| Desktop OpenGL renderer | NVIDIA RTX 5070 Ti | **AMD Radeon R5 340 (`radeonsi`, ACO)** | Crash-free KDE desktop |

### Step 2B Speed & VRAM Sweep (322.1M Params, `ctx=1024`, Headless RTX 5070 Ti)

| Config (`step2/model.py`) | `grad_ckpt` | `ce_chunk` | `compile` | Peak Alloc | Reserved | Steady-State Speed | Verdict |
| :--- | :---: | ---: | :---: | ---: | ---: | ---: | :--- |
| `--micro-batch 8` | On | `256` | Off | `5.51 GB` | `5.85 GB` | `17,822 BPE tok/s` | Baseline PASS |
| `--micro-batch 16` (old whole-model compile) | On | `256` | Whole | `13.76 GB` | OOM (`15.50 GB`) | — | Caught unrolled 64-chunk compile OOM |
| `--micro-batch 16 --compile` *(per-block)* | On | `2048` | Per-block | `6.44 GB` | `7.24 GB` | `24,438 BPE tok/s` | PASS (+37%, 7.4s compile) |
| `--micro-batch 4 --no-ckpt --compile` | Off | `2048` | Per-block | `8.70 GB` | `9.03 GB` | `27,727 BPE tok/s` | PASS (+56%) |
| **`--micro-batch 8 --no-ckpt --compile`** *(Winner)* | **Off** | **`2048`** | **Per-block** | **`12.13 GB`** | **`12.42 GB`** | **`29,574 BPE tok/s`** | **WINNER (+66%, ~118k chars/s!)** |

**Exact VRAM scaling proved live:** Static (`4.80 GB`) + `~0.92–0.97 GB` per uncheckpointed sequence → `micro_batch=8` hits **`12.42 GB` reserved** (~2.4 GB headroom below 15 GB) with zero recompute penalty!

---

## 8. Step 2C First Smoke Run & Debugging Log (`step2/train.py`)

### Initial 25-Step Live Telemetry (Before Bug Fix)
- **Throughput:** **`30,571–30,621 BPE tok/s`** (~122k chars/sec) at `micro_batch=8 × grad_accum=16 × ctx=1024 = 131,072` BPE tokens/step.
- **VRAM stability:** Held rock-steady at **`13.33 / 13.66 GB`** PyTorch (`14,422 MiB / 16,303 MiB` = **`14.08 GiB`** in `nvidia-smi`, `100%` GPU-Util, `277W`, `67°C`, `30%` fan) from step 5 through step 25 without moving by 1 MB.
- **Loss drop (first 25 steps / 3.3M tokens):** `10.995 → 8.733 → 6.946 → 5.970 → 5.794 → 5.690` (`val_loss 5.7069`, `ppl 300.92`, saved `best.pt`).

### Root Cause — Step 25 `IndexError: list index out of range` in `generate_preview`
- **Confirmed cause:** In `step2/model.py`, `GroupedQueryAttention.forward` used `kv_cache is not None` to decide *both* whether to concatenate past K/V *and* whether to return `new_kv = (k, v)`. During the **prefill** pass of `generate_preview`, `kv_caches` was initialized to `[None] * 24` (each layer's `kv_cache` is `None` because no past tokens exist yet), so every layer returned `new_kv = None`, producing an empty `new_caches = []`. On the very next decode token (`cur_pos = len(ids)`), indexing `kv_caches[0]` threw `IndexError`.
- **Fix:** Added an explicit `use_cache: bool = False` flag passed through `ModernTransformerBlock` and `GroupedQueryAttention`, decoupling *"is there past K/V to concat?"* (`kv_cache is not None`) from *"should we save and return `(k, v)` for the next decode step?"* (`use_cache=True`).

### Completed 100-Step Smoke Run (`13.1M` BPE Tokens, ~7 Minutes)
Ran `python step2/train.py --max-steps 100 --eval-every 25 --save-every 50` cleanly end-to-end:

| Step | Tokens Seen | `train_loss` | `val_loss` | Perplexity (`ppl`) | `gnorm` | Speed | VRAM (Alloc / Res) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `1` | `0.13M` | `10.995` | — | — | `25.06` | `22,027 tok/s` | `10.93 / 11.31 GB` |
| `25` | `3.3M` | `5.682` | `5.7113` | `302.25` | `0.69` | `30,551 tok/s` | `13.33 / 13.66 GB` |
| `50` | `6.6M` | `5.551` | `5.5371` | `253.95` | `0.44` | `30,565 tok/s` | `13.33 / 13.66 GB` |
| `55` | `7.2M` | `5.475` | — | — | **`3.82`** *(phase jump!)* | `30,566 tok/s` | `13.33 / 13.66 GB` |
| `75` | `9.8M` | `4.758` | `4.7487` | `115.43` | `0.83` | `30,565 tok/s` | `13.33 / 13.66 GB` |
| `100` | `13.1M` | `4.168` | **`4.1787`** | **`65.28`** | `0.27` | `30,566 tok/s` | `13.33 / 13.66 GB` |

- **Live phase transition caught at step 55:** After learning common word frequencies during steps 1–50 (`~5.55` plateau), `gnorm` jumped `0.44 → 3.82` at step 55 as attention/grammar circuits snapped into place — immediately dropping perplexity from **`253.95 → 65.28`** over the next 50 steps!
- **Step 100 sample (after only 2.8% of TinyStories):** `"Once upon a time, there was a little girl named Lily. She wanted to go to do in the bear and he couldn him about the pond."` *(and stopped cleanly by emitting an `EOT` token!)*
- **Saved checkpoints:** `step2/checkpoints/tinystories_322m/best.pt` (BF16) and `latest.pt` (full resumable state).

---

## 9. Step 2D Standalone KV-Cached Streaming Inference (`step2/sample.py`)

Loaded `step2/checkpoints/tinystories_322m/best.pt` (`step 100`, `val_loss 4.1787`, `712.7 MB` on SSD) into BF16 and ran live streaming generation (`temp=0.8`, `top_k=50`, `top_p=0.9`, `max_tokens=200`):

| Metric | Measured Value | Notes |
| :--- | ---: | :--- |
| Checkpoint size on SSD | `712.7 MB` | `614.5 MB` BF16 weights + `98.2 MB` duplicate tied `lm_head` key in `state_dict` |
| VRAM before `model.to("cuda")` | `0.0 MB` | Loaded into System RAM first |
| VRAM after `model.to("cuda")` | **`614.5 MB` (`0.60 GB`)** | Exact match: `322,097,152 × 2 bytes = 614.35 MB` (tied weights share 1 VRAM tensor!) |
| **Inference peak VRAM (w/ KV-cache)** | **`661.5 MB` (`0.65 GB`)** | **~21× less VRAM** than `13.66 GB` training peak! |
| Streaming decode speed | **`52.8 BPE tok/s`** | `200` tokens (~800 chars) in `3.78s` (~212 chars/sec) |

---

## 10. Step 3 Data Prep — FineWeb-Edu 2.5B BPE Shards & HF Teardown Note

Ran `python step2/prepare_data.py --dataset fineweb-edu --max-tokens 2500000000` (`HuggingFaceFW/fineweb-edu`, `sample-10BT`, `tiktoken` GPT-2 BPE, `uint16`):

| Shard | Tokens | Documents | Size on SSD |
| :--- | ---: | ---: | ---: |
| `step2/data/fineweb-edu/train.bin` | `2,500,000,000` | `2,421,760` | `4,768.4 MB` (`exact: 2.5B × 2B`) |
| `step2/data/fineweb-edu/val.bin` | `5,000,000` | `5,120` | `9.5 MB` |

- **BPE ratio:** **`4.60` characters/token** (~4.6× denser than Step 1; denser than TinyStories' `4.01` due to longer educational vocabulary).
- **Throughput:** `6.33M tok/s`, finished in **`399.2s`** (~6m 39s).
- **Observed teardown quirk (`exit status 134` / `PyGILState_Release`):** After closing `train.bin`, `val.bin`, and `meta.json` and printing `DONE!`, Python finalized while Hugging Face's streaming background prefetch thread was still fetching the next Parquet shard (`003_00000.parquet`), causing an `Aborted (core dumped)` teardown exit code `134`. Both `.bin` shards were already flushed and 100% intact, but the non-zero exit prevented `&&` from auto-starting `train.py` — proving the value of watching ramp-up (`step 5`) and running `prepare_data.py` and `train.py` as separate commands!

### Step 3B FineWeb-Edu 322M Midpoint (Paused Safely at Step `7,000 / 18,000`)
Ran ~8.75 hours continuously overnight with zero instability (`30,560 tok/s`, `13.33 / 13.66 GB` PyTorch, `14,422 MiB` `nvidia-smi`, `gnorm 0.20`, `278W`, `76°C`):
- **Tokens seen:** **`917.5M` BPE tokens** (~38.9% of target 18,000-step run)
- **Loss curve:** `11.049` (step 1) → `3.3169` (`ppl 27.58`, step 6,500) → **`3.2088`** (`ppl 24.75`, step 7,000, `best.pt` saved)
- **Live BF16 inference (`step2/sample.py` on `fineweb_322m/best.pt`):** **`614.5 MB`** weights / **`666.6 MB` (`0.65 GB`)** peak VRAM, **`54.5 BPE tok/s`** (`250` tokens in `4.58s`). Paused cleanly with `Ctrl + C` (`latest.pt` saved for exact `--resume`).

---

## 11. Step 2E Automated Sanity & Regression Tests (`step2/test_sanity.py`)

Ran `python step2/test_sanity.py` on `cuda` — **5/5 PASSED**:
1. **Tied embeddings:** shared `data_ptr` verified before & after BF16 checkpoint save/reload.
2. **KV-cache numerical equivalence:** prefill + 10-step decode vs. full parallel forward **`max_abs_diff = 2.38e-07`** (`< 1e-4`, float32 machine precision!).
3. **Checkpoint save & AdamW resume round-trip:** per-block `torch.compile` → `clean_state_dict()` (`0` `_orig_mod` keys) → exact weight equality & finite resumed step.
4. **Data-shard integrity:** all 4 `uint16` `.bin` shards (TinyStories + FineWeb-Edu) verified against `meta.json` & GPT-2 vocab bounds (`< 50,257`).
5. **Saved 322M checkpoint smoke load:** `fineweb_322m/best.pt` (`step=7000`, `val_loss=3.2088`) loaded cleanly with tied weights & finite logits.

---

## 12. Code Map — `step1_tiny_transformer.py`

- **GPU telemetry (`vram_mb`, `peak_vram_mb`):** Why `torch.cuda.synchronize()` is required before reading VRAM, and how PyTorch's active tensor count compares to `nvidia-smi`.
- **Data & tokenizer (`load_text`, `CharTokenizer`, `get_batch`):** How raw text becomes shifted `(x, y)` next-token pairs in RAM and transfers over PCIe to VRAM.
- **Model (`CausalSelfAttention`, `TransformerBlock`, `TinyTransformerLM`):** Q/K/V intuition, tensor shape flow `(B, T, C)`, Pre-RMSNorm + residual connections, weight tying, weight initialization (`std=0.02`), and autoregressive temperature sampling in `generate`.
- **Evaluation & loop (`estimate_val_loss`, `main`):** Why `model.eval()` + `@torch.no_grad()` saves VRAM and catches overfitting, plus the full 5-stage lifecycle.
