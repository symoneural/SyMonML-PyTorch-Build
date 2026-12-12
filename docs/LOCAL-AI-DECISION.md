# Local AI Decision: Tensors, GPT-OSS-20B & Symon-Coder-E

*(Companion summary inside SymonStack; full formatted `.docx`/`.pdf` editions live in `/home/google/icloud/SYMONFLEX/`, `/home/google/symoncloud/SYMONFLEX/`, `/home/google/share/SYMONFLEX/`, and Google Drive `local ai decision.{pdf,docx}`.)*

## 1. Live Split Compute & Tensor Architecture

| Plane | Runtime & Process | Tensor Footprint & Settings |
| :--- | :--- | :--- |
| **Serving (`:9200` CPU/RAM)** | `llama-server` (`engine/cpp/build/bin/llama-server`, zero PyTorch) | `symon-gpt-20b-MXFP4.gguf` (`12.83 GiB`, `20.91B` params, `459` tensors: `72` `MXFP4` MoE experts, `98` `BF16` attn/emb, `289` `F32` norms/gates/biases). Top-4 of 32 experts active per token (`~3.6B`), `64 Q / 8 KV` (8:1 GQA), `ctx=8192`, `--parallel 2`, `--cache-type-k/v f16`, `--cache-ram 2048`, `--n-gpu-layers 0`, `CPP_MLOCK=0`. `9.9–11.5 GiB` RAM RSS, **`0 MiB` VRAM**. Measured **`6.84 tok/s`** (`8.28 tok/s` idle). |
| **Training (`GPU` + `DDR4`)** | PyTorch `2.15.0+cu132` ([run_coder_rung.py](file:///home/google/SymonStack/training/symon-14b-coder/run_coder_rung.py)) | `Symon-Coder-E` (`2,960,151,040` dense params, `40L`, `d=2560`, `20 Q / 4 KV` GQA, `d_ff=7168`, `ctx=4096`, `grad_ckpt=True`, `mb=1`, `accum=32`). BF16 weights (`~5.51 GiB`) + BF16 grads (`~5.51 GiB`) + activations stay on RTX 5070 Ti (`~14.35 / 16.30 GiB` VRAM); `CPUOffloadedAdamW` keeps FP32 master (`~11.03 GiB`) + `m`/`v` (`~22.05 GiB`) + pinned BF16 DMA IO buffers in `94 GiB` DDR4 (`~60.9 GiB` RSS). |

## 2. Why `#21 GPT-OSS-20B` Beat the Other 24 Handbook Models

- **Models `#1–#6` (`GPT-2 124M`, `Pythia 1B–12B step0`):** Architecture/untrained random checkpoints (Stage 6 `step0` outputs noise; SymonStack already trains its own scratch ladder).
- **Models `#7–#17` (Stage 8 Pretrained Bases, `27B–671B`):** Completion bases only without chat/tool SFT, and mostly too large or too slow on DDR4 CPU bandwidth alongside `60.9 GiB` training RSS.
- **Models `#18–#25` (Ready-to-Chat):** Because RTX 5070 Ti VRAM is `88%` committed to training `Symon-Coder-E`, serving runs on CPU/DDR4 where token speed tracks **active weights streamed per token**: `#21 GPT-OSS-20B` reads **`~3.6B` active MXFP4** per token (~4x lighter than dense `14.8B` `#19 Qwen3 14B` / `#24 Qwen2.5-Coder-14B`), fits comfortably inside the `~12 GiB` RAM headroom (`9.9–11.5 GiB` vs `#23 Qwen3-Coder-30B-A3B`'s `~18.5+ GiB` file), and uses a clean **`Apache-2.0`** license (unlike gated `#20 Gemma 3` or Llama-AUP `#25 Dolphin 3.0`). Once GPU training pauses or Node 2/Dual-3090 arrives, `#24 Qwen2.5-Coder-14B` or `#19 Qwen3 14B` (or GPU-offloaded `gpt-oss-20b`) become drop-in options.

## 3. Why PyTorch Is Not Required & How Guardrails Work

- **No PyTorch on `:9200`:** Training requires autograd graphs, backpropagation, and FP32 AdamW state; frozen-weight inference only runs forward matrix ops in compiled C++ (`llama.cpp`/`ggml` AVX2/FMA kernels) exposed over localhost HTTP/SSE to FastAPI ([cpp_openweight.py](file:///home/google/SymonStack/engine/api/hooks/cpp_openweight.py)).
- **3-Layer Control Model:** (1) Upstream post-trained weight refusals + Harmony formatting live statically inside the `gpt-oss-20b` tensors; (2) offline local execution has **zero** OpenAI cloud moderation API or upstream telemetry; (3) **SymonStack** enforces [chat_guard.py](file:///home/google/SymonStack/engine/api/hooks/chat_guard.py) (`StreamingStopGuard`, control-tag stripping, `GROUNDED_PROSE_FALLBACK`), `SYMON_REQUIRE_AUTH=1`, Stripe billing metering, and the Customer Chat toggle — while `Symon-Coder-E` builds `external_base_weights = false` proprietary IP under `SymonSaysLLC Proprietary License 1.0`.
