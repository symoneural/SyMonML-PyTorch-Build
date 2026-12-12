# Symon 27B (`symon-27b`) — Commercial Fine-Tuning, Benchmarking & Commissioning Guide

> **Model Status:** `active_local`  
> **Base Weights & License:** `Qwen/Qwen3.8-27B` (**Apache-2.0** permissive commercial license)  
> **Serving Runtime:** `:9200` `llama-server` (`Symon-27B-IQ4_XS.gguf`, 100% RTX 5070 Ti 16GB GPU offload)  
> **Live WebUI Monitor:** `/portal/models/symon-27b/` · `/administration/models/`

---

## 1. Architecture & Commercial Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-27b` |
| **Display Brand** | `Symon 27B` by `SyMoNeuRaL` |
| **Architecture** | 64-layer Hybrid Gated DeltaNet (linear attention) + Gated Softmax Attention (`qwen35`) |
| **Native Context** | 262,144 tokens (16K–32K active window on workstation with f16 KV + Flash Attention) |
| **Fine-Tuning** | 4-bit NF4 QLoRA (`r=16, alpha=32`) over `Qwen/Qwen3.8-27B` + CPU BF16 merge |
| **Quantization** | `llama-imatrix` importance matrix + `llama-quantize IQ4_XS` with GGUF `SyMoNeuRaL` metadata |
| **Reasoning Controls** | Native Thinking Switch (`On` / `Off`) + Effort Tiers (`Moderate` / `High` / `Ultra`) |
| **RTX 5070 Ti Serve Fit** | ~14.0 GiB / 16,303 MiB VRAM (`-ngl 999 -fa on`), ~51.5 tok/s, ~0.16s direct TTFT |

---

## 2. Commercial SFT Corpus & Apache-2.0 Provenance

- **Corpus (`training/symon-27b/data/symon_27b_sft.jsonl`, 392 curated examples):**
  1. Permissive Apache-2.0 coding instruction pairs (`OpenCodeInstruct`, zero overlap with all 13 benchmark evaluation IDs).
  2. SyMoNeuRaL first-party identity, OpenAI-compatible `/v1/chat/completions` & prepaid billing awareness, strict JSON schema output, and grounded server-tool honesty (never fabricating live searches or connected tools).
- **Apache-2.0 Attribution Notice:** `Symon 27B` is a fine-tuned derivative of `Qwen/Qwen3.8-27B` (Alibaba Cloud, licensed under Apache License 2.0). Full Apache-2.0 terms and attribution metadata are preserved in GGUF KV tags and distributed `NOTICE` files.

---

## 3. Fine-Tuning, Quantization & Commissioning Pipeline

1. **QLoRA SFT (`training/symon-27b/finetune_symon27b.py`):** Loads full HF snapshot in NF4 quantized precision across RTX 5070 Ti + system RAM (`gradient_checkpointing`), trains text DeltaNet/Attention/MLP LoRA adapters across multiple epochs, and merges into full BF16 weights on CPU RAM.
2. **GGUF Conversion & Calibration:** `convert_hf_to_gguf.py` -> BF16 GGUF -> `llama-imatrix` calibration -> `llama-quantize IQ4_XS` with explicit `--override-kv` branding (`general.name=Symon 27B`, `general.organization=SyMoNeuRaL`, `general.license=apache-2.0`).
3. **Commercial Commissioning Gate:** Evaluates unseen coding suite (`ARENA_TASKS` 12/12 + `stripe_hmac_webhook`), reasoning modes (`Off` vs `Moderate`/`High`/`Ultra`), tok/s, TTFT, zero-prompt identity, tool honesty, and live end-to-end API/Stripe/UI regression tests before writing `training/symon-27b/commissioning_report.json` (**all_gates_passed: true** — `12/12` Arena, `49.52 tok/s`, `0.153s` direct TTFT, `14,846 MiB` VRAM).
4. **Open MCP & Pure `stdio` Stack:** Machine-local traffic defaults to `stdio` ([STDIO-VS-HTTP-BENCHMARK.md](file:///home/google/SymonStack/docs/STDIO-VS-HTTP-BENCHMARK.md)), while **Symon 27B** governs **22 verified keyless public & `stdio` MCP servers** across Chat, Code, and Image modes ([OPEN-MCP-REGISTRY.md](file:///home/google/SymonStack/docs/OPEN-MCP-REGISTRY.md)).
