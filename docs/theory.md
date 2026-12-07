# Transformer Engineering Theory & Reference (`SymonModelTraining`)

Core mental models, architectural choices, RTX 5070 Ti VRAM math, and the verified roadmap for training a Transformer from scratch.

---

## 1. Mental Models — Breaking the "Wiring Wall"

### A. Model ↔ Hardware (How VRAM Works)
Like a video game loading textures and meshes from **SSD → System RAM → GPU VRAM** so parallel cores can run shaders:
- An AI checkpoint file on SSD (`.pt`, `.safetensors`, `.gguf`) is just giant grids of numbers (**tensors** = learned weights and biases).
- `model.to("cuda")` copies those tensors from **SSD → RAM → PCIe → GPU VRAM**.
- **Inference** multiplies input tokens through those weight matrices layer by layer to produce next-token probabilities:
  - `Inference VRAM ≈ weights + KV-cache` (`96 MB` in Step 1, `0.65 GB` in Step 2 — **17–22× smaller** than training!).
- **Training** runs the same forward pass, *plus* keeps intermediate math (**activations**), computes nudges (**gradients**), and tracks **optimizer states** (`m` + `v`):
  - `Training VRAM = weights + activations + gradients + optimizer states` (`1,639 MB` in Step 1, `13.66–14.51 GB` in Step 2).

### B. Geometry Mental Model: Columns, Rows, Context & Where `N_HEADS` Comes From
- **`D_MODEL` (columns / width):** Number of features describing each token (`384` in Step 1, `1,024` in Step 2).
- **`N_LAYERS` (rows / depth):** Stacked Transformer blocks (`6` in Step 1, `24` in Step 2).
- **`CONTEXT_LEN` (lookback window):** How many past tokens fit in one sequence (`256` characters ≈ 45 words in Step 1; `1,024` BPE tokens ≈ 750–800 words in Step 2). It is a memory/speed knob (attention scales as $O(T^2)$), not a fixed constant.
- **`N_HEADS` (where it comes from!):** Does **not** add columns or parameters — it **slices `D_MODEL` vertically** into parallel specialist lanes via `.view(B, T, n_heads, head_dim)`. Standardizing on **`head_dim = 64`** (ideal for GPU Tensor Cores) directly sets `N_HEADS = D_MODEL ÷ 64`:
  - Step 1: `384 ÷ 64 = 6` heads (MHA)
  - Step 2: `1,024 ÷ 64 = 16` Query heads sharing `4` Key/Value heads (**4:1 GQA**, shrinking inference KV-cache 4×)

### C. Model ↔ UI ↔ Cloud ↔ MCP (Who Is the Client?)
> **The model itself is NOT an MCP client, NOT a server, and does NOT talk to UIs, files, or the internet.**

At its core, a model is a pure standalone math function in VRAM: `token IDs in → next-token probabilities out`. Everything else sits in thin layers *outside* it:

```text
[ Your UI / App / Agent ]   <-- THIS is the Client (browser, Antigravity, CLI, etc.)
     |                 |
     | (MCP Client)    | (HTTP / JSON API: same shape for localhost OR cloud!)
     v                 v
[ MCP Servers ]   [ Inference Server ]  <-- vLLM / Ollama / llama.cpp / Cloud API
(tools, files)         |
                       | (CUDA calls over PCIe)
                       v
                  [ Model in GPU VRAM ] <-- Just math! Pure weights & matrix ops.
```

---

## 2. Transformer Architecture Families

| Family | How Attention Works | Best For | Examples |
| :--- | :--- | :--- | :--- |
| **Decoder-only** *(used here)* | **Causal** (each token only sees earlier tokens) | Text generation, chat, coding, reasoning — general-purpose LLMs | GPT, Llama, Qwen, Mistral |
| **Encoder-decoder** | Bidirectional encoder reads input; causal decoder cross-attends | Paired input → output tasks: translation, summarization, audio → text | Original 2017 Transformer, T5, Whisper |
| **Encoder-only** | Full bidirectional (no autoregressive generation) | Embeddings, semantic search, classification, reranking | BERT, RoBERTa, ModernBERT |
| **Vision / Multimodal (ViT / DiT)** | Splits images into patches (visual tokens) | Image classification (ViT), diffusion (DiT), vision-language (VLM) | ViT, DiT, Flux, SigLIP |

### Classic (Step 1) vs. Modern (Step 2) Internals
- **Position info:** Learned `pos_emb` table (`256 × 384`) → **RoPE** (`rope_theta = 10,000.0`, zero params, rotates `Q` and `K` pairs so `Q·K` encodes relative distance `i − j`).
- **Normalization:** **Pre-RMSNorm** + Step 2 **QK-Norm** (per-head RMSNorm on `Q` and `K` prevents BF16 attention spikes).
- **MLP / FFN:** 2-matrix `4×` GELU (`8d²` params) → **SwiGLU** 3-matrix gated MLP (`gate_proj`, `up_proj`, `down_proj`, `d_ff = 2,816`).
- **Attention:** Fused `self.qkv` MHA (`6` heads) → **4:1 GQA** (`wq` `16` heads, `wk`/`wv` `4` heads) via fused `F.scaled_dot_product_attention(..., enable_gqa=True)`.

---

## 3. Parameter Count Math

### Exact Breakdown — Step 1 (`10.75M`) vs. Step 2 (`322.10M`)
| Component | Step 1 (`6L, d=384, v=65`) | Step 2 (`24L, d=1024, v=50,304`) |
| :--- | ---: | ---: |
| `token_emb` (tied with `lm_head`) | `24,960` | `51,511,296` *(tying saves 51.5M!)* |
| `pos_emb` / `RoPE` | `98,304` | `0` *(non-trainable cos/sin buffers)* |
| Attention / block | `589,824` (`4d²`) | `2,621,568` *(GQA saves 1.57M/block)* |
| MLP / block (~2/3 of brain) | `1,179,648` (`8d²` GELU) | `8,650,752` (`3 × 1024 × 2816` SwiGLU) |
| RMSNorms / block | `768` | `2,048` |
| All blocks (`N_LAYERS × block`) | `10,621,440` (`6 × 1.77M`) | `270,584,832` (`24 × 11.27M`) |
| `final_norm` + tied `lm_head` | `384 + 0` | `1,024 + 0` |
| **Grand Total** | **`10,745,088` (`41.0 MB` FP32)** | **`322,097,152` (`1.20 GB` FP32 / `614.5 MB` BF16)** |

### Shortcut Scaling Rules
$$\text{Standard Block} \approx 12 d_{\text{model}}^2 \qquad\Longrightarrow\qquad \text{Params} \approx N_{\text{layers}} \times 12 d_{\text{model}}^2 + (\text{vocab} \times d_{\text{model}})$$

- Baseline (`6` layers, `d = 384`): $6 \times 12 \times 384^2 \approx 10.6\text{M}$ (`10.75M` actual)
- Double `N_LAYERS` (`6 → 12`): **2×** params (~21.4M, linear in $L$)
- Double `D_MODEL` (`384 → 768`): **4×** params (~42.7M, quadratic in $d^2$)
- `N_LAYERS = 24`, `D_MODEL = 1024`, `vocab = 50,000` (untied MHA): **~353M** → **322.10M** actual with weight tying + 4:1 GQA + SwiGLU!

---

## 4. RTX 5070 Ti VRAM Math & Batch Size Sizing

Training VRAM splits into five measured buckets:
1. **Static FP32 state (`~4.80 GB` for 322M):** FP32 weights (`1.20 GB`) + FP32 gradients (`1.20 GB`) + FP32 AdamW `m` & `v` (`2.40 GB`) = ~16 bytes/param.
2. **Activations (`~0.86 GB` per uncheckpointed 1,024-token sequence):** Scales linearly with `micro_batch_size`. Turning `--grad-ckpt` on cuts this ~2–3× for ~20–25% slower throughput.
3. **Gradient-accumulation persistent gradient buffer (`+1.20 GB` in `train.py` vs. single-step `model.py`):** During `grad_accum` micro-steps `2..N`, the existing `1.20 GB` gradient tensor remains alive during the forward pass, explaining why `mb=8` is `12.13 GB` in `model.py` vs. `13.33 GB` in `train.py`, and `mb=9` is `12.99 GB` in `model.py` vs. `14.19 GB` in `train.py` (`15,288 MiB` `nvidia-smi`).
4. **Chunked Cross-Entropy (`ce_chunk_size=2048`):** Prevents materializing a giant `(B, T, 50304)` FP32 logits spike (saves `>1.5 GB`).
5. **CUDA context + PyTorch caching pool + Desktop (`~0.76 GB` headless; `+1.36 GB` if desktop runs on NVIDIA):** Reclaimed via `scripts/gpu-display-mode.sh compute`.

### Practical Tiers Under a 16 GB RTX 5070 Ti
| Tier | Model Size | Optimizer & Techniques | Peak PyTorch VRAM | Reality Check |
| :--- | :--- | :--- | :--- | :--- |
| **Sweet spot** *(Built & Running!)* | **~250M–400M** | Fused AdamW + BF16 + `grad_ckpt=False` (`mb=8–9`) + chunked CE | `13.66–14.51 GB` (`14.4–15.3 GiB` `smi`) | `30.5k–30.8k BPE tok/s`; trains 2.34B tokens in ~21h |
| **High-capacity** | **~500M–650M** | Standard AdamW + `--grad-ckpt` + grad accum | `~13.5–14.5 GB` | Slower tok/s; wants ~10B–13B tokens for Chinchilla-optimal quality |
| **Max-parameter** | **~750M–1.0B** | 8-bit AdamW (`bitsandbytes`/`torchao`) + `--grad-ckpt` + `mb=1–2` | `~13.5–14.8 GB` | Fits in VRAM, but 15B–20B tokens on 1 GPU takes days |

---

## 5. Core Training & Inference Mechanics (Proved Live)

- **Base Model vs. Chat Model:** Pretraining builds a base text-completion model; chat/instruction behavior comes in Step 4 via Supervised Fine-Tuning (SFT) + optional DPO/RL.
- **Training vs. Inference VRAM (`eval()` + `@torch.no_grad()`):** Disabling dropout and the autograd graph cuts VRAM **17×** in Step 1 (`1,639 → 96 MB`) and **21–22×** in Step 2 (`13.66–14.51 GB → 0.65 GB`).
- **Overfitting & Best-Validation Checkpointing:** Always monitor `val_loss` on held-out tokens and only overwrite `best.pt` on a new low (caught Step 1 overfitting at step `2,250 → 2,500`).
- **WSD Schedule (`Warmup → Stable → Decay`):** Flat peak LR (`6e-4`) lets you pause, change `micro_batch`/`grad_accum`, or extend training seamlessly via `--resume`; the final cosine cooldown (`16,200 → 18,000`) visibly sharpens validation loss (`3.1600 → 3.0979` at step `17,000`, `train_loss < 3.0`!).
- **Per-Block `torch.compile` + Fused AdamW:** Compiling each `ModernTransformerBlock` individually (Meta `torchtitan` pattern) fuses RMSNorm, RoPE, and SwiGLU into Triton kernels in ~6–8s (`+22%` in Step 1, `+66–72%` in Step 2) without triggering whole-model chunk-unroll OOMs.
- **BPE + `uint16` `.bin` + `numpy.memmap`:** Packs ~4.0–4.6 chars/token into 2-byte unsigned ints (`0..65,535`) streamed straight from NVMe with near-zero System RAM overhead.
- **KV-Cache Prefill vs. Decode (`step2/sample.py`):** Always separate `use_cache` from `kv_cache is not None` so prefill (`T > 1`, `is_causal=True`) populates the initial 4:1 GQA `(K, V)` cache (`24 MB` full `ctx=1024`), then single-token decode (`T = 1`, `is_causal=False`) runs in $O(1)$ per step with `temperature`, `top_k`, and `top_p` sampling (`52.8–54.5 BPE tok/s`).
- **Checkpoint Compatibility (`clean_state_dict()`):** Always save unwrapped weights (zero `_orig_mod.` keys) alongside `model_config` and `tokenizer`.

---

## 6. Project Roadmap Status

- **Step 1 `[Done]`:** Minimal `10.75M` PyTorch Transformer (`step1_tiny_transformer.py` + `sample.py`) proving SSD → RAM → VRAM → training → checkpoint → inference live.
- **Step 2 `[Done]`:** Modern `322.10M` Decoder-only architecture (`step2/`: RoPE, RMSNorm, QK-Norm, 4:1 GQA, SwiGLU, tied embeddings, `ctx=1024`, `uint16` memmap, per-block `torch.compile`, chunked CE, WSD schedule, KV-cached streaming sampler, 5/5 CUDA regression tests, headless AMD display mode).
- **Step 3 `[97% Complete — Step 17,460 / 18,000]`:** Full `~2.34B`-token FineWeb-Edu pretraining run (`val_loss = 3.0979`, `ppl = 22.15` at step `17,000`; `mb=9 × accum=14` running at `15,288 MiB` / `30.7k tok/s`, finishing in ~38 min).
- **Step 4 `[Next]`:** Instruction/chat SFT fine-tuning on the finished `fineweb_322m/best.pt` base model + optional local HTTP API & chat UI (~50 lines) to see Model ↔ Server ↔ UI wiring firsthand.
