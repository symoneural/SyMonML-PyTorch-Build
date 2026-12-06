# Transformer From Scratch — Quick Reference

This project builds a decoder-only Transformer (same core blueprint as GPT / Llama / nanoGPT) using **~10 standard PyTorch building blocks** — no hidden frameworks, no magic.

## 1. The 5-Stage Data & Hardware Flow

```text
SSD (text file)
  -> System RAM (token IDs + newly initialized weight tensors)
    -> GPU VRAM via model.to("cuda") (weights copied over PCIe to RTX 5070 Ti)
      -> Training Loop in BF16 (forward -> loss -> backward gradients -> AdamW update)
        -> SSD Checkpoint (.pt saved weights) + Standalone Text Generation
```

## 2. The ~10 PyTorch Building Blocks

| Component | PyTorch API | Where to Look It Up |
| :--- | :--- | :--- |
| Core neural layers | `nn.Embedding`, `nn.Linear`, `nn.RMSNorm`, `nn.GELU`, `nn.Dropout`, `nn.ModuleList` | Official `torch.nn` docs |
| Causal self-attention | `F.scaled_dot_product_attention(..., is_causal=True)` | Official PyTorch SDPA / FlashAttention docs — fused version of `softmax(QKᵀ / √d) · V` |
| Loss & sampling | `F.cross_entropy`, `F.softmax`, `torch.multinomial` | Official `torch.nn.functional` & `torch` docs |
| Mixed precision (BF16) | `torch.amp.autocast("cuda", dtype=torch.bfloat16)` | Official `torch.amp` (Automatic Mixed Precision) docs |
| GPU & VRAM telemetry | `model.to("cuda")`, `torch.cuda.memory_allocated()`, `torch.cuda.max_memory_allocated()` | Official `torch.cuda` / CUDA Semantics docs |
| Training loop & saving | `torch.optim.AdamW`, `zero_grad`, `loss.backward()`, `clip_grad_norm_`, `optimizer.step()`, `torch.save()` | Official PyTorch Quickstart & Optimization tutorials |

## 3. Architecture Blueprint

```text
token IDs
  -> Token Embedding + Positional Info
  -> N × TransformerBlock:
       x = x + CausalSelfAttention(RMSNorm(x))   # tokens share context
       x = x + MLP(RMSNorm(x))                   # tokens transform features
  -> Final RMSNorm -> LM Head Linear -> next-token logits
```

Modern defaults used here (and in Llama / Qwen / Mistral):
- **Pre-Norm `RMSNorm`** instead of Post-LayerNorm (faster, more stable)
- **`bias=False`** on linear projections
- **Fused SDPA** (`is_causal=True`) instead of manually building an attention mask matrix
- **Weight tying** between the input token embedding and output projection

## 4. Step-by-Step Build Log

### Step 1A — Verify Linux GPU & Python `[Done]`
Confirmed NVIDIA RTX 5070 Ti (`16,303 MiB`, CUDA `13.4` driver, `~1.4 GB` used by KDE desktop) and `Python 3.13.5`:

```bash
nvidia-smi
python --version
```

### Step 1B — Create & Activate Virtual Environment `[Done]`
Isolated project packages inside `~/projects/AGY/.venv`:

```bash
python -m venv .venv
source .venv/bin/activate
which python
```

### Step 1C — Configure `requirements.txt` & Install CUDA PyTorch `[Done]`
Pinned PyTorch's CUDA index (with Blackwell support) in `requirements.txt` and installed `torch` (`2.15.0+cu132`, `Triton 3.9.0`) + `numpy`:

```bash
cat << 'EOF' > requirements.txt
--extra-index-url https://download.pytorch.org/whl/cu128
torch>=2.7.0
numpy
EOF

pip install --upgrade pip
pip install -r requirements.txt
```

### Step 1D — Verify Python → RTX 5070 Ti VRAM `[Done]`
Allocated a `4096 × 4096` BF16 tensor on CUDA (`32 MB`) and multiplied `y = x @ x` (`32 MB`), confirming **`64.0 MB`** live VRAM:

```bash
python -c "import torch; x = torch.randn(4096, 4096, device='cuda', dtype=torch.bfloat16); y = x @ x; print('PyTorch:', torch.__version__, '| GPU:', torch.cuda.get_device_name(0), '| VRAM used:', round(torch.cuda.memory_allocated()/1024**2, 1), 'MB')"
```

### Step 1E — Train Step 1 Tiny Transformer (`step1_tiny_transformer.py`) `[Done]`
Built and documented a 10.75M-parameter decoder-only Transformer (`D_MODEL=384`, `N_HEADS=6`, `N_LAYERS=6`, `CONTEXT_LEN=256`, `BATCH_SIZE=64`) on TinyShakespeare:
- Trained 600 steps in **~14 seconds** (~685k tok/s), dropping loss `4.32 → 1.91`
- Saved trained weights (`41.0 MB`) to `checkpoints/step1_tiny_transformer.pt`
- Peak PyTorch VRAM: `1,639 MB` (`2,206 MiB` in `nvidia-smi` under `Type: C`)

```bash
# Terminal 1 (training)
source .venv/bin/activate
python step1_tiny_transformer.py

# Terminal 2 (live GPU telemetry)
watch -n 0.5 nvidia-smi
```

### Optional Steps Up to Now `[Optional — Not Yet Run]`
Useful checks and experiments you can run anytime on top of Steps 1A–1E (none required to move on):

- **Inspect every saved weight matrix on disk** (prints tensor names, shapes, and parameter counts inside `checkpoints/step1_tiny_transformer.pt`):
  ```bash
  python -c "import torch; ckpt = torch.load('checkpoints/step1_tiny_transformer.pt', weights_only=False); [print(f'{k:35s} {str(list(v.shape)):15s} {v.numel():>10,}') for k, v in ckpt['model_state_dict'].items()]"
  ```
- **Lock exact working package versions** (reproducible snapshot of `.venv`):
  ```bash
  pip freeze > requirements.lock.txt
  ```
- **Initialize local `git` + `.gitignore`** (track code/notes while ignoring `.venv/`, `data/`, and `checkpoints/`):
  ```bash
  printf ".venv/\n__pycache__/\ndata/\ncheckpoints/\n" > .gitignore
  git init
  ```
- **Power-limit the RTX 5070 Ti for cooler/quieter runs** (drops below `84°C / 85%` fan):
  ```bash
  sudo nvidia-smi -pl 250   # cap at 250W (use -pl 330 to restore default)
  ```
- **Step 1 knob experiments:** increase `D_MODEL` / `N_LAYERS` / `BATCH_SIZE` to watch `nvidia-smi` climb toward `~14 GB`.

### Step 1F — Load Saved Checkpoint for Standalone Inference (`sample.py`) `[Done]`
Created `sample.py` to load `checkpoints/step1_tiny_transformer.pt` from SSD → RAM (`0.0 MB` VRAM) → GPU VRAM (`41.0 MB` weights only) in `eval()` / `no_grad()` mode and ran interactive prompts (`ROMEO:`, `JULIET:`, `KING:`, `First Citizen:`):
- **Inference peak VRAM:** **`96.0 MB`** (~17× less than the `1,639 MB` training peak!)

```bash
source .venv/bin/activate
python sample.py
```

### Step 1G — Upgrade Step 1 with `torch.compile`, Fused AdamW, 2,500 Steps & Best-Val Checkpointing `[Done]`
Updated `step1_tiny_transformer.py` (`USE_COMPILE=True`, `fused=True`, `DROPOUT=0.2`, `MAX_STEPS=2500`, best-`val_loss` saving via `raw_model.state_dict()`) and re-ran:
- **Throughput:** jumped `~685k → ~830k–846k tok/s` (**+22% faster** after ~11s step-1 Triton compile)
- **VRAM:** dropped `2,206 → 2,114 MiB` in `nvidia-smi` (`1,639 → 1,602 MB` PyTorch peak)
- **Best checkpoint:** `val_loss 1.493` at step `2,250` (caught overfitting at step `2,500` where `train_loss` fell to `1.306` while `val_loss` rose to `1.495`)

#### Checkpoint Compatibility Checklist (How to Keep `sample.py` Working)
When modifying a training script, `sample.py` stays compatible **as long as you preserve these 4 rules**:
1. **Save `raw_model.state_dict()`** — never `train_model.state_dict()` after `torch.compile()`, or every key gets an `_orig_mod.` prefix and fails to load.
2. **Keep the checkpoint dict keys `sample.py` reads:** `"model_state_dict"`, `"chars"`, and `"config"` (`d_model`, `n_heads`, `n_layers`, `context_len`). Adding *extra* keys (e.g., `"best_val_loss"`) is always safe.
3. **Don't change layer names or block structure in-place** (e.g., renaming `self.qkv`, flipping `bias=True`, or swapping `pos_emb` → `RoPE` / `GELU` → `SwiGLU`). When we upgrade architecture in Step 2, we'll put it in its own clean files + checkpoint folder so Step 1 stays intact.
4. **Always save the tokenizer/vocab (`chars`) inside the `.pt` file** so `sample.py` maps token IDs identically.

*(Things you **can** freely tweak without breaking `sample.py`: `MAX_STEPS`, `BATCH_SIZE`, `LEARNING_RATE`, `DROPOUT`, `USE_COMPILE`, optimizer settings, and `D_MODEL`/`N_LAYERS`/`N_HEADS`/`CONTEXT_LEN` — because `sample.py` reads those 4 sizes straight from `ckpt["config"]`!)*

### Step 2 — Modern Full-Scale Transformer (~322M Params, < 15 GB Total VRAM) `[Done — Pipeline Complete]`
Built piece by piece inside `step2/` (keeping Step 1 completely untouched):

- **Step 2A — BPE Data Pipeline (`step2/config.py`, `step2/prepare_data.py`) `[Done]`:**
  Installed `tiktoken`, `datasets`, `tqdm`, `tensorboard` and streamed `roneneldan/TinyStories` from Hugging Face into `uint16` memory-mapped binary shards:
  - `step2/data/tinystories/train.bin`: **`473,992,006` tokens** (`2,119,489` stories, `904.1 MB`)
  - `step2/data/tinystories/val.bin`: **`4,765,918` tokens** (`21,990` stories, `9.1 MB`)
  - BPE ratio: **`4.01` chars/token** (~4× denser than Step 1), finished in `93.7s`
  ```bash
  pip install -r requirements.txt
  python step2/prepare_data.py --dataset tinystories
  ```
- **Step 2B — Modern Model & `< 15 GB` VRAM Preflight Guard (`step2/model.py`) `[Done]`:**
  RoPE, RMSNorm, QK-Norm, GQA (`16 Q / 4 KV`), SwiGLU, tied embeddings (`322,097,152` params), per-block `torch.compile` (`compile_blocks()`), `ce_chunk=2048`, `expandable_segments:True`, KV-cache support, and built-in 3-step VRAM preflight guard.
  - **Winning config locked into `step2/config.py`:** `--micro-batch 8 --no-ckpt --compile` → **`12.13 GB` alloc / `12.42 GB` reserved**, **`29,574 BPE tok/s`** (~118k chars/s, **+66%** faster than uncompiled baseline!).
  ```bash
  python step2/model.py --micro-batch 8 --no-ckpt --compile
  ```
- **Step 2B (Workstation Upgrade) — Headless RTX 5070 Ti Compute Mode (`scripts/gpu-display-mode.sh`) `[Done]`:**
  Moved both X11 (`/etc/X11/xorg.conf.d/99-amd-compute-mode.conf`) and OpenGL/Mesa (`/etc/environment`, overriding `GBM_BACKEND=nvidia-drm` & `__GLX_VENDOR_LIBRARY_NAME=nvidia`) off the RTX 5070 Ti (`PCI:1:0:0`) onto the secondary AMD Radeon R5 340 (`PCI:2:0:0`, `amdgpu`, `radeonsi`, `1920×1080`) with **zero cables unplugged** — RTX 5070 Ti idle dropped from **`1,413 MiB → 18 MiB`** (`No running processes found`, `5W`, `46°C`), reclaiming **`~1.36 GB`** of pure CUDA VRAM!
  ```bash
  # Check current display mode
  bash scripts/gpu-display-mode.sh status

  # Switch to AMD-only display + Mesa OpenGL (RTX 5070 Ti headless compute -> ~0 MiB idle VRAM)
  sudo bash scripts/gpu-display-mode.sh compute
  # Save open work, then restart SDDM (logs out graphical session):
  sudo systemctl restart sddm

  # Switch back to normal dual-monitor NVIDIA primary anytime:
  sudo bash scripts/gpu-display-mode.sh normal --restart

  # Emergency TTY rollback (Ctrl+Alt+F3):
  sudo bash ~/projects/AGY/scripts/gpu-display-mode.sh normal --restart
  ```
- **Step 2C — Full-Scale Trainer (`step2/train.py`) `[Done — Smoke Test Verified]`:**
  `numpy.memmap` streaming from `train.bin`/`val.bin`, BF16 + per-block `torch.compile` + fused AdamW, gradient accumulation (`8 × 16 × 1024 = 131,072` BPE tokens/update), WSD LR schedule, resumable `latest.pt` + BF16 best-val `best.pt`, TensorBoard logging, and periodic KV-cached live story generation.
  - **100-step smoke test (`13.1M` tokens, ~7 min):** **`30,565 BPE tok/s`**, rock-steady **`13.33 / 13.66 GB`** PyTorch (**`14,422 MiB`** `nvidia-smi`), `val_loss` dropped `10.995 → 4.1787` (`ppl 65.28`), saved `best.pt` & `latest.pt`.
  ```bash
  # 7-minute smoke test (~100 steps = 13.1M BPE tokens) [Done]:
  python step2/train.py --max-steps 100 --eval-every 25 --save-every 50

  # Watch live loss curves in a browser (optional):
  tensorboard --logdir step2/runs

  # Resume seamlessly into a full run (e.g. 2,000 steps = 262M BPE tokens, ~2.4 hours):
  python step2/train.py --resume --max-steps 2000 --eval-every 100 --save-every 250
  ```
- **Step 2D — KV-Cached Streaming Sampler (`step2/sample.py`) `[Done]`:**
  Loaded BF16 `best.pt` (`712.7 MB` on SSD → **`614.5 MB`** tied weights in VRAM → **`661.5 MB` / `0.65 GB`** inference peak with 4:1 GQA KV-cache, **~21× smaller** than `13.66 GB` training!) and streamed live word-by-word at **`52.8–54.5 BPE tok/s`** (upgraded with UTF-8-safe multi-byte streaming so smart quotes/apostrophes never print ``).
  ```bash
  python step2/sample.py
  python step2/sample.py --checkpoint step2/checkpoints/fineweb_322m/best.pt --temp 0.7 --max-tokens 250
  ```
- **Step 2E — Automated Sanity & Regression Tests (`step2/test_sanity.py`) `[Done]`:**
  All 5 tests passed on CUDA: tied embeddings (`data_ptr`), KV-cache equivalence (**`max_abs_diff = 2.38e-07`**), per-block `torch.compile` + AdamW resume round-trip (`0` `_orig_mod` keys), 4 `uint16` `.bin` data shards verified, and `fineweb_322m/best.pt` (`step=7000`, `val_loss=3.2088`) smoke load. Also added `collect_env_metadata()` into `run_summary.json` in `step2/train.py`.
  ```bash
  python step2/test_sanity.py
  ```

### Step 3 — 22-Hour General-Knowledge Pretraining Run on FineWeb-Edu (`~2.36B` Tokens) `[In Progress]`
- **Step 3A — FineWeb-Edu BPE Shards `[Done]`:** Streamed & tokenized `2.5B` train tokens (`4,768.4 MB`, `2.42M` docs, `4.60` chars/tok) + `5M` val tokens (`9.5 MB`) in `399.2s` (`6.33M tok/s`). *(Note: run `prepare_data.py` separately from `train.py` rather than chaining with `&&`, as HF streaming's background prefetch thread can trigger a harmless teardown `exit 134` after files are already written.)*
- **Step 3B — 18,000-Step Pretraining (`~2.36B` tokens, ~21.5h, 1,800-step WSD cooldown) `[In Progress]`:**

```bash
df -h ~   # verified: 271G free on /home NVMe
systemd-inhibit --what=sleep bash -c '
  set -o pipefail
  source .venv/bin/activate && \
  python step2/train.py \
    --data-dir step2/data/fineweb-edu \
    --checkpoint-dir step2/checkpoints/fineweb_322m \
    --log-dir step2/runs/fineweb_322m \
    --max-steps 18000 --warmup-steps 300 --decay-steps 1800 \
    --eval-every 500 --save-every 500 \
    --preview-prompt "The reason the sky looks blue is because" \
    2>&1 | tee -a step2/fineweb_322m.log
'
```

*(Resume anytime if stopped with `Ctrl+C` by running the `step2/train.py` command with `--resume`.)*

### Step 4 — Post-Training: Instruction / Chat SFT & Custom Domain Adaptation `[Planned]`
- Fine-tune your pretrained `fineweb_322m` base model on instruction/chat data (SFT) so it answers questions & follows instructions, and/or adapt it on your own Google Drive documents.

## 5. Primary References

- **PyTorch Official Docs:** https://docs.pytorch.org/docs/stable/  
  *(Key pages: `torch.nn`, `scaled_dot_product_attention`, `torch.amp`, `CUDA semantics`)*
- **Andrej Karpathy's `nanoGPT`:** https://github.com/karpathy/nanoGPT  
  *(Plus his walkthrough video: "Let's build GPT: from scratch, in code, spelled out")*