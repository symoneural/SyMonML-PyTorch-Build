# Model Checkpoints (`checkpoints/`) — In-Depth Guide to Every `*.pt` File

Every model family in **SymonModelTraining** stores its trained weights in its own dedicated checkpoint subfolder — launched via the model-first scripts under [`training/`](../README.md):

```text
checkpoints/
├── README.md                  # You are here — complete anatomy of every *.pt file
├── tiny_transformer/          # 10.75M char-level Transformer (TinyShakespeare)
│   ├── README.md
│   ├── best.pt                # 41.0 MB  — lowest val_loss weights (inference)
│   └── latest.pt              # 41–123 MB — latest weights (+ AdamW state on fresh runs)
├── tinystories_322m/          # 322.1M modern Transformer (TinyStories 474M BPE tokens)
│   ├── README.md
│   ├── best.pt                # 713 MB   — BF16 inference weights (loads as 614.5 MB VRAM)
│   ├── latest.pt              # 3.7 GB   — FP32 weights + FP32 AdamW states (resumable)
│   └── run_summary.json       # Run metrics + exact GPU/driver/PyTorch versions
└── fineweb_322m/              # 322.1M modern Transformer (FineWeb-Edu 2.5B BPE tokens)
    ├── README.md
    ├── best.pt                # 713 MB   — BF16 inference weights (step 17,000, val_loss 3.0979)
    ├── latest.pt              # 3.7 GB   — FP32 weights + FP32 AdamW states (resumable)
    └── run_summary.json       # Run metrics + exact GPU/driver/PyTorch versions
```

---

## 1. What Is a `.pt` File Under the Hood?

A PyTorch `.pt` file is **not a black-box executable** — it is a standard **ZIP archive** containing:
1. A small Python dictionary (`data.pkl`) storing metadata (`step`, `val_loss`, `model_config`, `tokenizer`, etc.) and a table mapping each layer name (like `"blocks.0.attn.wq.weight"`) to a binary storage ID.
2. Raw contiguous numeric arrays (`data/0`, `data/1`, …) holding the exact floating-point weights (and optimizer states in `latest.pt`).

When you run `torch.load(path, map_location="cpu", weights_only=False)`, PyTorch reads those raw numbers from **NVMe SSD → System RAM** as a plain Python `dict`. Then `model.load_state_dict(ckpt["model_state_dict"])` copies them into the matching layers, and `model.to("cuda")` copies them over PCIe into **RTX 5070 Ti VRAM**.

---

## 2. `best.pt` vs. `latest.pt` — Why Every Folder Has Both

Every model keeps **two** checkpoints for two completely different jobs:

| Aspect | `best.pt` (Inference / Chat) | `latest.pt` (Resume Training) |
| :--- | :--- | :--- |
| **When it is written** | Only when held-out `val_loss` sets a **new all-time low** (guards against overfitting!) | Every `save_every` steps (and on clean exit / `Ctrl+C`) |
| **Weight precision** | **BF16** (`2 bytes/param`) for 322M models; **FP32** (`4 bytes/param`) for `tiny_transformer` | **FP32** (`4 bytes/param`) full master precision |
| **AdamW optimizer states (`m` & `v`)** | **Not stored** (`0 bytes`) | **Stored in full FP32** (`8 bytes/param` — 2 extra copies of every weight!) |
| **Size on SSD (`322.1M`)** | **`~713 MB`** (`~614.5 MB` tied in VRAM) | **`~3.7 GB`** (`~3.60 GB` tensors + zip overhead) |
| **Size on SSD (`10.75M`)** | **`41.0 MB`** | **`~123 MB`** (after a fresh run with AdamW state) |
| **Used by** | `sample/sample_tiny.py` / `sample/sample_322m.py` | `train/train_322m.py --resume` |

### Why Is `322M best.pt` `713 MB` on SSD but Only `614.5 MB` in GPU VRAM?
Our `322,097,152`-parameter model **ties** `token_emb.weight` (`50,304 × 1,024 = 51.5M` params) and `lm_head.weight` so they share **one** tensor in GPU VRAM:
- `322,097,152 × 2 bytes (BF16) = 644,194,304 bytes = 614.35 MiB` (**`614.5 MB`** in VRAM with tiny RoPE buffers).
- When `save_best_inference_checkpoint()` converts each entry in `clean_state_dict()` to `.to(torch.bfloat16).cpu()`, `token_emb.weight` and `lm_head.weight` become two independent BF16 CPU tensors on disk (`+98.25 MB`), totaling `614.4 + 98.3 ≈ 712.7 MB` on SSD.
- On reload into `ModernTransformerLM`, `load_state_dict()` copies the values into the tied layer — and Test #1 of `test_sanity.py` proves `lm_head.weight.data_ptr() == token_emb.weight.data_ptr()`, so **GPU VRAM only allocates `614.5 MB`**!

### Why Is `322M latest.pt` `~3.7 GB`?
Add up the exact FP32 bytes per parameter (`322,097,152` params):
1. **FP32 Master Weights (`model_state_dict`):** `322.1M × 4 B` = **`1.20 GiB`** *(plus `~196 MiB` for tied key entry)*
2. **FP32 AdamW Momentum (`exp_avg` / `m`):** `322.1M × 4 B` = **`1.20 GiB`**
3. **FP32 AdamW Variance (`exp_avg_sq` / `v`):** `322.1M × 4 B` = **`1.20 GiB`**
4. **Total on SSD:** `~3.60–3.75 GiB` — which lets `--resume` continue AdamW's momentum and step count identically without losing a single step of optimization history!

### Atomic Saving (`*.pt.tmp`) & Clean Compile Keys (`0` `_orig_mod.`)
- **Crash-proof writes:** Every checkpoint is first written to `<name>.pt.tmp` and then swapped atomically via `tmp_path.replace(path)`. If you hit `Ctrl+C` or lose power mid-save, your previous `best.pt` or `latest.pt` stays 100% intact.
- **Portable keys:** `torch.compile()` wraps layer names with `._orig_mod.`. Both `train/train_tiny.py` (via `raw_model.state_dict()`) and `model/model_322m.py` (via `clean_state_dict()`) strip all `._orig_mod.` prefixes before saving so any checkpoint loads cleanly in compiled or uncompiled mode.

---

## 3. Exact Schema & Breakdown of Every `*.pt` File

### A. `checkpoints/tiny_transformer/best.pt` & `latest.pt` (`10.75M` Params)
- **Model:** 6 layers, `D_MODEL=384`, `N_HEADS=6`, `CONTEXT_LEN=256`, `65`-character TinyShakespeare vocabulary (`10,745,088` params).
- **Exact dictionary keys inside `best.pt` (`41.0 MB`):**
  - `"model_state_dict"` — FP32 weights (`token_emb`, `pos_emb`, `6 × blocks.{attn,mlp,norm1,norm2}`, `final_norm`, tied `lm_head`)
  - `"chars"` — Sorted list of the `65` characters forming the tokenizer lookup table
  - `"config"` — `{"d_model": 384, "n_heads": 6, "n_layers": 6, "context_len": 256}`
  - `"step"`, `"val_loss"`, `"best_val_loss"` (`1.493`), `"best_step"` (`2250`)
- **Additional key inside `latest.pt` (`~123 MB` on fresh runs):**
  - `"optimizer_state_dict"` — Full FP32 AdamW momentum (`m`) and variance (`v`) buffers (`+82 MB`)
- **Inference VRAM:** **`96.0 MB`** (`41.0 MB` weights + `~55 MB` forward buffers — **17× less** than training's `1,602 MB`).

### B. `checkpoints/tinystories_322m/best.pt` & `latest.pt` (`322.1M` Params)
- **Model:** 24 layers, `d_model=1024`, `16` Q / `4` KV GQA, `d_ff=2816` SwiGLU, `context_len=1024`, `vocab_size=50,304`, RoPE (`theta=10,000`), QK-Norm, tied embeddings (`322,097,152` params).
- **Exact dictionary keys inside `best.pt` (`712.7 MB` SSD → `614.5 MB` VRAM):**
  - `"model_state_dict"` — BF16 weights (`0` `_orig_mod.` keys)
  - `"model_config"` — Serialized `ModelConfig.to_dict()` (reconstructs exact architecture automatically)
  - `"step"`, `"val_loss"`, `"tokens_seen"`, `"tokenizer"` (`"gpt2"`), `"dtype"` (`"bfloat16"`)
- **Exact dictionary keys inside `latest.pt` (`~3.7 GB`):**
  - `"model_state_dict"` (FP32 master weights)
  - `"optimizer_state_dict"` (FP32 AdamW `exp_avg` + `exp_avg_sq` + step counters)
  - `"model_config"`, `"train_config"`, `"step"`, `"best_val_loss"`, `"tokens_seen"`, `"tokenizer"`
- **Inference VRAM:** **`0.65 GB`** (`661.5 MB` peak with 4:1 GQA KV-cache — **21× smaller** than training).

### C. `checkpoints/fineweb_322m/best.pt` & `latest.pt` (`322.1M` Params)
- **Model:** Identical `322.1M` architecture pretrained on `2.50B` BPE tokens of `HuggingFaceFW/fineweb-edu` (`sample-10BT`).
- **Schema:** Identical contract to `tinystories_322m/{best.pt, latest.pt}`.
- **Current verified record (`best.pt`):**
  - Saved at **step `17,000`** (`2,210.7M` tokens seen during WSD cosine cooldown)
  - **`val_loss = 3.0979`** (**perplexity `22.15`** — narrowed 50,257 BPE tokens down to ~22 plausible next tokens!)
  - Verified by `test_sanity/test_sanity.py` Test #5 (clean BF16 CUDA load, tied `data_ptr`, finite logits)
- **Inference VRAM & Speed:** **`0.65 GB`** (`666.6 MB` peak — **22× smaller** than `14.51 GB` training!), streaming at **`~54.5 BPE tok/s`**.

---

## 4. Quick Inspection Snippet (Peek Inside Any `.pt` File)

```bash
.venv/bin/python -c "
import torch
ckpt = torch.load('checkpoints/fineweb_322m/best.pt', map_location='cpu', weights_only=False)
print('Keys:', list(ckpt.keys()))
print('Step:', ckpt.get('step'), '| val_loss:', ckpt.get('val_loss'), '| dtype:', ckpt.get('dtype'))
sd = ckpt['model_state_dict']
print('Tensors:', len(sd), '| Example:', list(sd.items())[0][0], list(sd.items())[0][1].shape, list(sd.items())[0][1].dtype)
"
```
