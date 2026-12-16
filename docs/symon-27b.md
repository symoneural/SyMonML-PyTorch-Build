# Symon 27B (`symon-27b`) — Commercial Fine-Tuning, Benchmarking & Commissioning Guide

> **Model Status:** `active_local`  
> **Base Weights & License:** `Qwen/Qwen3.8-27B` (**Apache-2.0** permissive commercial license)  
> **Serving Runtime:** `symon-stdio` (llama.cpp, `engine/cpp/build/bin/symon-stdio`), started by the engine API on the first chat and driven over a stdin/stdout pipe — no TCP port. Model file `~/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf`. Full live settings: [What is live](#4-what-is-live-and-how-to-check-it)  
> **Live WebUI Monitor:** `/portal/models/symon-27b/` · `/administration/models/`

---

## 1. Architecture & Commercial Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-27b` |
| **Display Brand** | `Symon 27B` by `SyMoNeuRaL` |
| **Architecture** | `qwen35` hybrid: 64 layers + 1 multi-token-prediction layer (GGUF `block_count` 65); full softmax attention every 4th layer (`full_attention_interval` 4), Gated DeltaNet linear attention in the rest |
| **Trained Context** | 262,144 tokens (GGUF `context_length`) |
| **Live Context** | 4,096 tokens per chat: 8,192 total (`CPP_CTX_SIZE`) shared by 2 parallel slots (`CPP_PARALLEL`), `q8_0` K/V cache, flash attention on |
| **Fine-Tuning** | 4-bit NF4 QLoRA (`r=16, alpha=32`) over `Qwen/Qwen3.8-27B` + CPU BF16 merge |
| **Quantization** | `llama-imatrix` importance matrix + `llama-quantize IQ4_XS` with GGUF `SyMoNeuRaL` metadata |
| **Reasoning Controls** | Native Thinking Switch (`On` / `Off`) + Effort Tiers (`Moderate` / `High` / `Ultra`) |
| **GPU Placement** | All layers requested on the RTX 5070 Ti (`CPP_GPU_LAYERS=999`), but llama.cpp auto-fit (`--fit on --fit-target 384`) decides at each load how many actually fit while keeping 384 MiB free; the vision projector stays on the CPU (`--no-mmproj-offload`) |
| **Measured Speed** | Commissioning, 2026-12-12: 49.52 tok/s mean generation, 0.153 s direct TTFT, 14,846 MiB VRAM. Live through the site, 2026-12-16: 43.8–48.6 tok/s ([PRODUCTION-BASELINES-SYMON-27B.md](PRODUCTION-BASELINES-SYMON-27B.md)) |

---

## 2. Commercial SFT Corpus & Apache-2.0 Provenance

- **Corpus (`training/symon-27b/data/symon_27b_sft.jsonl`, 392 curated examples):**
  1. Permissive Apache-2.0 coding instruction pairs (`OpenCodeInstruct`, zero overlap with all 13 benchmark evaluation IDs).
  2. SyMoNeuRaL first-party identity, OpenAI-compatible `/v1/chat/completions` & prepaid billing awareness, strict JSON schema output, and grounded server-tool honesty (never fabricating live searches or connected tools).
- **Apache-2.0 Attribution Notice:** `Symon 27B` is a fine-tuned derivative of `Qwen/Qwen3.8-27B` (Alibaba Cloud, licensed under Apache License 2.0). The GGUF records `general.license = apache-2.0` and `general.base_model.name = Qwen/Qwen3.8-27B`. The repo has no `NOTICE` file yet; one must ship with any distributed copy of the weights.

---

## 3. Fine-Tuning, Quantization & Commissioning Pipeline

1. **QLoRA SFT (`training/symon-27b/finetune_symon27b.py`):** Loads full HF snapshot in NF4 quantized precision across RTX 5070 Ti + system RAM (`gradient_checkpointing`), trains text DeltaNet/Attention/MLP LoRA adapters across multiple epochs, and merges into full BF16 weights on CPU RAM.
2. **GGUF Conversion & Calibration:** `convert_hf_to_gguf.py` -> BF16 GGUF -> `llama-imatrix` calibration -> `llama-quantize IQ4_XS` with explicit `--override-kv` branding (`general.name=Symon 27B`, `general.organization=SyMoNeuRaL`, `general.license=apache-2.0`).
3. **Commercial Commissioning Gate:** Evaluates unseen coding suite (`ARENA_TASKS` 12/12 + `stripe_hmac_webhook`), reasoning modes (`Off` vs `Moderate`/`High`/`Ultra`), tok/s, TTFT, zero-prompt identity, tool honesty, and live end-to-end API/Stripe/UI regression tests before writing `training/symon-27b/commissioning_report.json` (**all_gates_passed: true** — `12/12` Arena, `49.52 tok/s`, `0.153s` direct TTFT, `14,846 MiB` VRAM).
4. **Open MCP & Pure `stdio` Stack:** Machine-local traffic defaults to `stdio` ([STDIO-VS-HTTP-BENCHMARK.md](file:///home/google/SymonStack/docs/STDIO-VS-HTTP-BENCHMARK.md)), while **Symon 27B** routes to the keyless public & `stdio` MCP servers in `engine/api/data/open_mcp_registry.json` (22 registered, 16 enabled as of 2026-12-16) across Chat, Code, and Image modes ([OPEN-MCP-REGISTRY.md](file:///home/google/SymonStack/docs/OPEN-MCP-REGISTRY.md)).

---

## 4. What is live, and how to check it

Ask the running engine instead of trusting this page:

```bash
.venv/bin/python scripts/inspect_live_model.py          # or --json, or --sha256 to hash the loaded file
```

It reads the `symon-stdio` process's command line and its memory map, proves which `.gguf` is loaded (path +
inode), and prints that file's GGUF metadata and the process's GPU memory. Exit 3 means standby: no model is
loaded until the next chat message.

Live configuration as of 2026-12-16 (service `symonstack.service`, `scripts/start_stack.sh`):

| Setting | Value | Source |
| --- | --- | --- |
| Model file | `~/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf` (15.3 GB) | default in `engine/api/hooks/cpp_stdio_client.py`; `SYMON_GGUF_MODEL` unset |
| GGUF identity | `Symon 27B`, `SyMoNeuRaL`, `apache-2.0`, base `Qwen/Qwen3.8-27B`, `IQ4_XS`, 27B, 755 tensors | the file's header |
| Engine | `symon-stdio` over stdin/stdout, started on the first chat, idle until then (`SYMON_AUTOLOAD=0`) | `cpp_stdio_client.py` |
| Context | `--ctx-size 8192 --parallel 2 --kv-unified` → 4,096 tokens per chat | `CPP_CTX_SIZE`, `CPP_PARALLEL` |
| KV cache | `--cache-type-k q8_0 --cache-type-v q8_0`, `--flash-attn on` | defaults in `cpp_stdio_client.py` |
| GPU | `CPP_GPU_LAYERS=999`, `--fit on --fit-target 384` (llama.cpp decides the split at load) | service environment |
| Memory | `--load-mode mmap+mlock` (`CPP_MLOCK=1`), `--cache-ram 24576` MiB prompt cache in host RAM | service environment |
| Vision | `--mmproj mmproj-BF16.gguf --no-mmproj-offload` (CPU), `--image-max-tokens 1024` | service environment |
| Concurrency | 2 chats at a time (`SYMON_MAX_CONCURRENT_CHATS`, default 2), up to 24 queued | `engine/api/hooks/queue_guard.py` |
