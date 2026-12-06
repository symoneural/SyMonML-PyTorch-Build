# Transformer Engineering Theory & Reference

Core mental models, architectural choices, RTX 5070 Ti VRAM math, and the 7-stage roadmap for training a Transformer from scratch.

---

## 1. Mental Models — Breaking the "Wiring Wall"

### A. Model ↔ Hardware (How VRAM Works)
Like a video game loading textures and meshes from **SSD → System RAM → GPU VRAM** so parallel cores can run shaders:
- An AI checkpoint file on SSD (`.pt`, `.safetensors`, `.gguf`) is just giant grids of numbers (**tensors** = learned weights and biases).
- `model.to("cuda")` copies those tensors from **SSD → RAM → PCIe → GPU VRAM**.
- **Inference** multiplies input tokens through those weight matrices layer by layer to produce next-token probabilities:
  - `Inference VRAM ≈ weights + KV-cache` (short-term conversation scratchpad).
- **Training** runs the same forward pass, *plus* keeps intermediate math (**activations**), computes nudges (**gradients**), and tracks **optimizer states**:
  - `Training VRAM = weights + activations + gradients + optimizer states` (~4–8× inference VRAM).

### B. Model ↔ UI ↔ Cloud ↔ MCP (Who Is the Client?)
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

- **Local vs. Cloud:** Swapping a local GPU for a cloud API is changing one URL (`http://localhost:8000/v1` → `https://api.provider.com/v1`) and an API key.
- **Tool Use / MCP:** The **Host App** runs a loop — when the model outputs text requesting a tool, the App (acting as MCP Client) calls the MCP Server, injects the result back as text, and calls the model again.
- **Why this helps during training:** You can ignore UI, Cloud, and MCP completely until you have a trained checkpoint file on disk.

---

## 2. Transformer Architecture Families

| Family | How Attention Works | Best For | Examples |
| :--- | :--- | :--- | :--- |
| **Decoder-only** *(most common)* | **Causal** (each token only sees earlier tokens) | Text generation, chat, coding, reasoning — general-purpose LLMs | GPT, Llama, Qwen, Mistral |
| **Encoder-decoder** | Bidirectional encoder reads input; causal decoder cross-attends to it | Paired input → output tasks: translation, summarization, audio → text | Original 2017 Transformer, T5, Whisper |
| **Encoder-only** | Full bidirectional (no autoregressive generation) | Embeddings, semantic search, classification, reranking | BERT, RoBERTa, ModernBERT |
| **Vision / Multimodal (ViT / DiT)** | Splits images into patches (visual tokens) | Image classification (ViT), diffusion (DiT), vision-language (VLM) | ViT, DiT, Flux, SigLIP |

### Decoder-Only Deep Dive *(Current Focus)*
*Examples: TinyLlama 1.1B, GPT, Llama, Qwen, Mistral, `step1_tiny_transformer.py`*
- **What it does:** Autoregressive next-token prediction with masked causal self-attention in a single unified stack (no cross-attention).
- **Why it fits here:** Simple, standard architecture; easy to train from scratch; plays cleanly with PyTorch's fused causal `F.scaled_dot_product_attention`.

### Classic (2017) vs. Modern Transformer Internals
- **Position info:** Sinusoidal / learned embeddings → **RoPE** (Rotary Position Embeddings; generalizes better to longer contexts).
- **Normalization:** Post-LayerNorm → **Pre-RMSNorm** (faster, more stable) + optional **QK-Norm** (prevents attention logit spikes).
- **MLP / FFN:** 2-layer ReLU/GELU → **SwiGLU** (gated 3-matrix MLP; better loss per parameter).
- **Attention:** Standard MHA → **GQA** (Grouped-Query Attention; shrinks KV cache at inference) via PyTorch's fused **`F.scaled_dot_product_attention`**.
- **MoE (Mixture of Experts):** Higher capacity per FLOP, but stores all experts in VRAM and adds routing complexity — skip for a first single-GPU build.

---

## 3. Parameter Count Math

### Exact Breakdown — `step1_tiny_transformer.py` (`D_MODEL = 384`, `N_LAYERS = 6`)

| Component | Matrix Shape | Parameters |
| :--- | :--- | ---: |
| Token embeddings (`token_emb`) | `65 × 384` | `24,960` |
| Position embeddings (`pos_emb`) | `256 × 384` | `98,304` |
| **Per Transformer block** (× 6 layers): | | |
| ↳ `norm1` (`RMSNorm`) | `384` | `384` |
| ↳ `attn.qkv` (Q, K, V projections) | `384 × 1,152` | `442,368` |
| ↳ `attn.out_proj` | `384 × 384` | `147,456` |
| ↳ `norm2` (`RMSNorm`) | `384` | `384` |
| ↳ `mlp` layer 1 (expand 4×) | `384 × 1,536` | `589,824` |
| ↳ `mlp` layer 2 (shrink back) | `1,536 × 384` | `589,824` |
| *Subtotal for 1 block* | | `1,770,240` |
| **All 6 blocks** (`6 × 1,770,240`) | | **`10,621,440`** |
| Final norm (`final_norm`) | `384` | `384` |
| Output head (`lm_head`) | *(tied to `token_emb`)* | `0` extra |
| **Grand Total** | | **`10,745,088`** |

### Shortcut Formula
Inside one standard Transformer block (width $d = d_{\text{model}}$):
- **Attention:** $4 d^2$ (`qkv` is $3 d^2$, `out_proj` is $1 d^2$)
- **MLP:** $8 d^2$ (two $4 d^2$ matrices — **2/3 of a Transformer's parameters are in the MLP**)
- **Total per block:** $\approx 12 d^2$

$$\text{Parameters} \approx N_{\text{layers}} \times 12 d_{\text{model}}^2 + (\text{vocab\_size} \times d_{\text{model}})$$

- Baseline (`6` layers, `d = 384`): $6 \times 12 \times 384^2 \approx 10.6\text{M}$
- Double `N_LAYERS` (`6 → 12`): **2×** params (~21M, linear)
- Double `D_MODEL` (`384 → 768`): **4×** params (~42M, quadratic $d^2$)
- `N_LAYERS = 24`, `D_MODEL = 1024`, `vocab = 50,000`: **~353M** params (RTX 5070 Ti sweet spot)

---

## 4. Maxing Out an RTX 5070 Ti Under 15 GB VRAM

Training VRAM splits into four buckets for a model with $P$ parameters:
1. **Static model + optimizer memory:**
   - Standard BF16 autocast + FP32 AdamW: **~16 bytes/param** (FP32 weights + FP32 grads + 2× FP32 Adam states).
   - Memory-efficient optimizer (8-bit AdamW via `bitsandbytes`/`torchao`, or pure-BF16 + Adafactor/Muon): **~6–10 bytes/param**.
2. **Activations:** Scales with `micro_batch × seq_len × layers × d_model`. **Activation checkpointing** cuts this 3–5× for ~25% extra compute.
3. **Output logits tensor (`[B, T, vocab_size]`):** Hidden OOM culprit (`B=8, T=2048, V=50k` in FP32 is ~3.3 GB). **Chunked / fused cross-entropy** eliminates most of this spike.
4. **CUDA + PyTorch allocator + Desktop overhead:** ~0.8–1.5 GB (plus ~1.3–1.4 GB for KDE desktop on a single-GPU machine).

### Practical Tiers Under a 14.5 GB Ceiling

| Tier | Model Size | Optimizer & Techniques | Peak VRAM | Single-GPU Reality Check |
| :--- | :--- | :--- | :--- | :--- |
| **Sweet spot** *(Recommended)* | **~250M–400M** | Standard AdamW + BF16 + light checkpointing + chunked CE | ~12.5–14.5 GB | Fast throughput; actually trains enough tokens (5B–8B+) to become coherent |
| **High-capacity** | **~500M–650M** | Standard AdamW + full activation checkpointing + grad accum | ~13.5–14.5 GB | Slower tok/s; wants ~10B–13B tokens to approach Chinchilla-optimal quality |
| **Max-parameter** | **~750M–1.0B** | 8-bit AdamW (or Muon/Adafactor) + full checkpointing + micro-batch 1–2 | ~13.5–14.8 GB | Fits in VRAM, but 15B–20B tokens on 1 GPU takes days |

> Always include a **2-step VRAM preflight check** that verifies `torch.cuda.max_memory_allocated()` stays below your cap before launching a long run.

---

## 5. End-to-End Training Options (The 7 Stages)

1. **Data Pipeline**
   - *Datasets:* **TinyStories** (~500M tokens, fast coherent English), **FineWeb-Edu** (10B sample, modern general knowledge), OpenWebText / Cosmopedia / WikiText-103, or custom `.txt`/`.jsonl`.
   - *Loading:* **Pre-tokenized memory-mapped shards** (`.bin` + `numpy.memmap`, fastest & deterministic resume) vs. live Hugging Face streaming.
2. **Tokenizer**
   - **Prebuilt BPE** (`tiktoken` 50k or Llama/Mistral 32k — 32k–50k is far friendlier to 16 GB VRAM than 128k–200k), **custom BPE** (`tokenizers` / `sentencepiece`), or character-level (learning only).
3. **Model Architecture**
   - Decoder-only; context `512` / `1024` / `2048`; tied vs. untied embeddings (tying saves 50M–100M params at 32k–50k vocab); scaled residual init ($1 / \sqrt{2 N_{\text{layers}}}$).
4. **Precision & Hardware Acceleration (Blackwell)**
   - **BF16 mixed precision** (native, no `GradScaler`), **TF32** (`allow_tf32 = True`), **Flash SDPA**, **`torch.compile` + Triton** (native on Linux), optional **FP8** (`torchao`) after BF16 baseline works.
5. **Memory Controls**
   - Micro-batch size + **gradient accumulation** (e.g. `4 × 16 = 64`), **activation checkpointing**, **chunked cross-entropy**.
6. **Optimizer & LR Schedule**
   - *Optimizers:* **Fused AdamW** (decay 2D weights only), **8-bit AdamW** (`bitsandbytes`/`torchao`), or **Muon** (hidden 2D matrices) + AdamW (embeddings/norms).
   - *Schedules:* Linear warmup + **Cosine decay** or **WSD (Warmup → Stable → Decay)** (lets you branch off a finished checkpoint anytime).
   - *Stability:* Global gradient norm clipping (`1.0`).
7. **Training Loop, Logging, Eval & Inference**
   - Resumable checkpoints (weights, optimizer, scheduler, step, RNG, shard offset), TensorBoard / JSONL logging, validation perplexity + periodic generations, standalone KV-cached inference script, and optional later SFT / LoRA / DPO.

---

## 6. Core Training & Inference Mechanics (Proved in Step 1)

### Base Model vs. Chat / Instruction Model
- A freshly pretrained Transformer is a **base text-completion model**: it predicts what text naturally continues your prompt (`KING:` → next line of a play).
- Chat assistants (ChatGPT, Claude, Antigravity) start as base models and go through **post-training** (Supervised Fine-Tuning on Q&A transcripts + RL/DPO) to learn how to follow instructions and answer questions.

### Training vs. Inference VRAM (`eval()` + `@torch.no_grad()`)
- During **training**, PyTorch stores weights, gradients, AdamW momentum states (`m` & `v`), and all layer activations needed for backpropagation (`1,639 MB` in Step 1).
- During **inference**, `model.eval()` disables dropout and `@torch.no_grad()` tells PyTorch not to build an autograd graph or keep activations — only the weights (`41 MB`) plus tiny single-batch forward/BF16 scratch buffers (`~55 MB`) sit in VRAM (`96 MB` total, **~17× smaller** than training).

### Overfitting, Dropout & Best-Validation Checkpointing
- **Train loss** measures performance on text the model updates its weights on; **val loss** measures performance on held-out text it never trains on.
- **Overfitting** happens when `train_loss` keeps dropping while `val_loss` flattens or rises — the model is memorizing specific training passages instead of learning general patterns.
- **Dropout** (e.g., `0.2`) randomly zeroes a fraction of activations each step so the network can't rely on brittle memorized pathways.
- **Best-validation checkpointing** only overwrites the saved `.pt` file when `val_loss` hits a new low, protecting your checkpoint even if you train past the optimal point.

### Why `torch.compile` (Triton) + Fused AdamW Are Faster *and* Use Less VRAM
- Standard eager PyTorch launches many small CUDA kernels sequentially; each kernel reads tensors from GPU VRAM (HBM) and writes intermediate results back out to VRAM.
- **`torch.compile()`** traces the model graph on step 1 (~10–20s compile pause) and uses **Triton** to **fuse** multiple ops into fewer custom GPU kernels, keeping intermediate values in ultra-fast on-chip SRAM instead of round-tripping to VRAM — giving both higher throughput (`+22%` in Step 1) and lower VRAM (`-92 MiB`).
- **`fused=True` AdamW** updates all parameter tensors in a single fused CUDA pass instead of looping per-tensor in Python.
- **Wrapper gotcha:** Keep a reference to the unwrapped `raw_model` before calling `torch.compile(raw_model)` so `raw_model.state_dict()` saves clean weight keys (without `_orig_mod.` prefixes) and `raw_model.generate()` doesn't trigger recompilations on changing sequence lengths.

### Temperature Sampling (Turning Scores into Text)
- The model outputs raw scores (**logits**) for every token in the vocabulary.
- Dividing logits by `temperature` before `softmax` reshapes the probability distribution:
  - **Low temperature (`0.5–0.7`):** sharpens peaks → safer, more predictable, sometimes repetitive.
  - **High temperature (`1.0–1.2`):** flattens peaks → more creative/varied, higher risk of nonsense.
- `torch.multinomial(probs, 1)` rolls a weighted die using those probabilities to pick the next token. *(In Step 2 we'll add `top-k` / `top-p` filtering to cut off the noisy tail.)*

### Prompt Sensitivity & Typo Robustness
- Character-level and BPE tokenizers never throw an "unknown word" error on typos — they break unfamiliar spellings into valid smaller token IDs and run attention normally.
- Because attention matches patterns across the exact token sequence, **structural cues** (like `NAME:` → newline → dialogue) still fire reliably, while **corrupted spellings** weaken specific topic/entity associations (causing the model to drift toward more generic or unrelated contexts).

### BPE Tokenization, `uint16` Shards & Hugging Face Streaming (Step 2A)
- **Why BPE beats characters:** Byte-Pair Encoding merges common letter sequences into subwords/words (`" the"` = 1 token instead of 4). In TinyStories, GPT-2 BPE averaged **4.01 characters/token**, packing ~4× more meaning into the same context window.
- **Why `uint16` `.bin` files + `numpy.memmap`:** Every GPT-2 token ID (`0..50,256`) fits in a 2-byte unsigned integer (`uint16`, max `65,535`). Writing raw `uint16` bytes to `train.bin` stores 474M tokens in just `904 MB`, and `np.memmap` lets the OS page random training slices straight from SSD with near-zero RAM and zero CPU tokenization overhead during GPU training.
- **How Hugging Face `datasets` streaming works:** `load_dataset("roneneldan/TinyStories", split="train", streaming=True)` pulls Parquet data over HTTPS in small batches without caching raw multi-GB files on disk; each batch is BPE-encoded in Rust (`tiktoken`) and appended straight to `train.bin` with an `EOT` (`50256`) boundary token between stories so unrelated stories don't bleed into one another.
- **Streaming teardown gotcha (`exit 134` / `PyGILState_Release`) & Bash `&&`:** HF streaming uses a background prefetch thread to fetch the next Parquet shard ahead of time. When your main thread hits `--max-tokens`, closes `train.bin`/`val.bin`, and begins shutting down Python (`finalizing`), that background thread can hit a closed socket (`Bad file descriptor`) and trigger `PyGILState_Release` (`exit 134` / `SIGABRT`). The written `.bin` shards are already 100% intact, but Bash `A && B` only runs `B` when `A` returns exit code `0` — so always run `prepare_data.py` and `train.py` as separate steps (and verify `step 5` starts cleanly!).

### Per-Block `torch.compile`, Activation Checkpointing & KV-Cache (Step 2B)
- **Why per-block `torch.compile` beats whole-model compile:** Compiling a whole 24-layer model with a chunked cross-entropy loop unrolls every layer and chunk into one giant compiler graph (minutes of CPU compile time and memory spikes). Compiling each `ModernTransformerBlock` individually (`compile_blocks()`, the pattern used in Meta's `torchtitan`) compiles 1 block in ~6–7s and reuses it across all 24 layers.
- **Activation checkpointing trade-off:** Turning `use_grad_checkpoint=True` cuts VRAM ~2–3× (great for fitting bigger models/batches), at ~20–25% slower throughput from recomputing activations in backward. On a headless 16 GB RTX 5070 Ti, our 322M model fits with `grad_ckpt=False` at `micro_batch=8` (`12.42 GB` reserved), giving maximum speed (`29,574 BPE tok/s`).
- **KV-Cache is inference-only (0 MB during training):** Training processes all `1,024` tokens in parallel with no KV-cache. During autoregressive inference (`sample.py`), training states vanish and 4:1 GQA keeps a full 1,024-token KV-cache tiny (`2 × 24 layers × 4 kv_heads × 64 dim × 1024 tokens × 2 bytes = 24 MB`).
- **Prefill vs. Decode KV-Cache phases:** Autoregressive generation always runs in two distinct phases:
  1. **Prefill (`T > 1`, `kv_cache=None`, `use_cache=True`, `is_causal=True`):** processes the full prompt in parallel with causal masking and **populates** the initial `(K, V)` cache for every layer.
  2. **Decode (`T = 1`, `kv_cache=(past_k, past_v)`, `use_cache=True`, `is_causal=False`):** feeds only 1 new token, concatenates its `(k, v)` onto the cache, and attends to all past tokens in $O(1)$ per step without causal masking.
  *(Implementation rule: always separate `use_cache` from `kv_cache is not None` so prefill still returns the initial `(K, V)` tensors!)*

### Checkpoint Compatibility (`state_dict` Contract)
A `.pt` checkpoint is just a Python dictionary of `{tensor_name: tensor_values}` plus whatever metadata you pack beside it (`config`, `chars`). PyTorch's `model.load_state_dict(...)` requires **every key name and every tensor shape** to match the model class you instantiate:
- **Safe to change (keeps old checkpoints & `sample.py` compatible):**
  - Training-only knobs: `MAX_STEPS`, `BATCH_SIZE`, `LEARNING_RATE`, `DROPOUT`, optimizer choice (`fused=True`), LR schedule, or adding *new* metadata keys (like `best_val_loss`, `best_step`).
  - `torch.compile()` — **as long as** you save `raw_model.state_dict()`, never the compiled wrapper.
- **Breaks compatibility (requires a matching loader or fresh checkpoint):**
  1. **Saving a compiled wrapper directly:** `torch.compile` prefixes every key with `_orig_mod.` (`_orig_mod.blocks.0...`), causing `Missing/Unexpected key(s)` in an uncompiled loader.
  2. **Renaming or changing layers:** renaming `self.qkv` → `self.qkv_proj`, adding `bias=True`, or swapping `GELU` MLP → `SwiGLU` changes key names/shapes.
  3. **Mismatched model dimensions:** changing `D_MODEL`, `N_LAYERS`, `N_HEADS`, or `CONTEXT_LEN` without reading `ckpt["config"]` in the loader causes shape-mismatch errors.
  4. **Changing the tokenizer/vocab:** changing `chars` or switching to BPE changes `vocab_size` (or scrambles which token ID maps to which text) unless tokenizer info is saved inside the checkpoint.
  5. **Renaming required checkpoint dict keys:** renaming `"model_state_dict"`, `"chars"`, or `"config"` causes `KeyError` in `sample.py`.

---

## 7. Roadmap & Recommended Step 2 Blueprint

### Why Linux Was Worth the Switch
- **`torch.compile` + Triton** work natively (30–50% speedup in Step 2).
- First-class Linux wheels for `bitsandbytes`, `liger-kernel`, and `torchao` FP8.
- Native CLI workflow (`python -m venv .venv`, `source .venv/bin/activate`, `watch -n 0.5 nvidia-smi`).

### Three-Phase Learning Path
- **Step 1 *(Done)*:** Minimal ~250-line PyTorch Transformer (`step1_tiny_transformer.py`) proving SSD → RAM → VRAM → training → checkpoint → generation live.
- **Step 2 *(Next big build)*:** Modern Decoder-only (~300M–400M params: RoPE, RMSNorm, SwiGLU, GQA, QK-Norm, tied embeddings, 1024–2048 context) on pre-tokenized `.bin` shards (TinyStories smoke test → FineWeb-Edu), BF16 + Flash SDPA + activation checkpointing + chunked CE + Fused AdamW (or Muon) + WSD schedule + strict `< 15 GB` VRAM guard + TensorBoard + KV-cached generation.
- **Step 3 *(Later)*:** Wrap your saved checkpoint in a tiny local HTTP API + chat UI (~50 lines) to see Model ↔ Server ↔ UI wiring firsthand.
