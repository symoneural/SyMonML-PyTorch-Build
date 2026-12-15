# SyMoNeuRaL Model Creation, Adaptation & Evaluation Roadmap

Documents SymonStack's complete end-to-end model engineering pipeline across all **20 first-party & adapted tracks** (`training/registry.json`) while strictly preserving **`Symon 27B`** as our production inference baseline.

---

## 1. Protected Production Baseline (`Symon 27B`)

Verified from [commissioning_report.json](../training/symon-27b/commissioning_report.json) and live `/health`:
- **Model ID:** `symon-27b` (`Symon 27B`, `Apache-2.0`, fine-tuned from `Qwen/Qwen3.8-27B` via NF4 QLoRA + `llama-imatrix` `IQ4_XS` calibration).
- **Binary Runtime:** Native CUDA `sm_120a` `engine/cpp/build/bin/symon-stdio` + `llama-server` (`15,318,431,360` bytes GGUF).
- **Measured Commissioning Performance (`NVIDIA GeForce RTX 5070 Ti 16,303 MiB`):**
  - `14,846 MiB` loaded VRAM · `3.331 s` boot · `0.153 s` direct TTFT · `49.52 tok/s` mean generation (`419.6 tok/s` prompt processing) · `12/12` unseen coding Arena · `1.486 s` vision probe (`mtmd` enabled) · `8192` production context window.
- **Policy:** Never swap, unload, or overwrite production `Symon-27B-IQ4_XS.gguf` or live `symonstack.service` without explicit gate verification and founder approval.

---

## 2. Fifteen-Stage Model Engineering Pipeline

| Stage | Toolchain / Script Reference | Verification & Governance |
| :--- | :--- | :--- |
| 1. **Base Model Selection** | Check HF Hub card + VRAM budget (`models/cards/` blueprint from `symon-studio` + `training/registry.json`) | Verify commercial license compatibility (`Apache-2.0` / `MIT` preferred; block unclear/non-commercial weights). |
| 2. **License & Data Provenance** | `~/.agents/skills/placement-triage/SKILL.md`, `training/registry.json` commercial guards | Enforce MVTec block on vision inspection, preserve attribution notices (`MODELS-LICENSE`, `USAGE_POLICY`). |
| 3. **Dataset Prep & Validation** | `datasets 5.2.0`, `scripts/verify_fresh_holdout_no_overlap.py`, DuckDB (isolated) | Fail build on train/validation n-gram/ID overlap or PII/credential leakage (`symoncloud_storage.sh` hygiene). |
| 4. **Tokenizer Development** | `transformers 5.27.0`, custom BPE / tiktoken parity tests (`training/test_all.py`) | Verify round-trip special tokens, control tags (`StreamingStopGuard`), code FIM spans, and math symbols. |
| 5. **Pretraining Experiments** | `training/symon-322m-instruct/`, `symon-14b-coder` 7-rung ladder (`322M -> 14B`), `engine/training/` | Train small/medium rungs (`<=1.16B`) on RTX 5070 Ti + 96 GiB RAM; reserve `>=7B` scratch trunks for multi-GPU FSDP clusters. |
| 6. **Supervised Fine-Tuning (SFT)** | `training/symon-27b/finetune_symon27b.py` & `symon-322m-instruct/sft/` | Deterministic seeds, checkpoint recovery (`test_checkpoint_recovery.py`), zero synthetic identity drift. |
| 7. **LoRA & QLoRA** | `peft 0.22.0`, `bitsandbytes 0.51.0`, `accelerate 1.16.0` (NF4 4-bit) | Verify `<13.5 GiB` peak training VRAM when running locally alongside standby schedule. |
| 8. **Model Merging & Adaptation** | `torch 2.15.0` BF16 adapter merge (`lora` + base trunk) + `symon_vision_core.safetensors` | Verify SHA-256 of merged BF16 shards before deleting intermediate adapters. |
| 9. **Distillation & Quantization** | `engine/cpp/build/bin/llama-imatrix` + `llama-quantize` | Generate calibration matrix from held-out clean domain mix; compare `Q5_K_M`, `Q4_K_M`, `IQ4_XS` from SAME BF16 trunk. |
| 10. **GGUF & Safetensors Exports** | `llama.cpp` `convert_hf_to_gguf.py` + `safetensors 0.8.0` | Record exact converter git SHA and output byte checksums (`make sync-push` to MinIO + `symoncloud:SymonDev/models/`). |
| 11. **Multimodal Evaluation** | `libmtmd` (`vision: true`), `engine/app/sigils/`, `training/symon-*` | Score grounded captioning/OCR/matting and abstain on unreadable regions (no hallucinated serials). |
| 12. **Tool-Calling Evaluation** | `tests/test_open_mcp_gateway.py`, `symon_public_intel`, `open_mcp_orchestrator.py` | Measure tool selection precision (`0` false triggers on casual chat, `100%` SSRF blocking, `math_offload` accuracy). |
| 13. **Coding & Reasoning Eval** | 12/12 Arena coding tasks, `symon_eval`, `Reasoning Off/Moderate/High/Ultra` | Confirm bounded `<think>` tokens don't truncate final code blocks or leak internal control tokens. |
| 14. **Performance & VRAM Bench** | `nvidia-smi`, `nvcc`/`ncu`/`nsys`, `llama-server` telemetry | Record cold boot ms, TTFT, prompt tok/s, decode tok/s, peak MiB VRAM across ctx `4096`/`8192`/`16384`. |
| 15. **Registry & Release Mgmt** | `training/registry.json`, MinIO `local/symon-model-training`, `symoncloud_storage.sh` | Canary benchmark gate MUST beat or match `Symon 27B` before requesting founder swap approval. |

---

## 3. Future Candidate Evaluation Protocol: `Qwen4-35B` Candidate

- **Status:** `[Proposal / Future Eval Track]` — Do NOT replace `Symon 27B` without reproducible commissioning wins AND explicit owner approval.
- **Hardware Reality Check (`RTX 5070 Ti 16,303 MiB VRAM + 96 GiB System RAM`):**
  - If `Qwen4-35B` is **MoE (`~35B total / ~3B active`)**, an `IQ4_XS` / `Q4_K_M` GGUF totals `~19–22 GiB` — exceeding `16,303 MiB` VRAM by `~4–6 GiB`. Serving requires selective expert-FFN CPU offload (`--n-cpu-moe` / split GPU layers) across PCIe + 96 GiB DDR5, trading tok/s for higher active capacity.
  - If `Qwen4-35B` is **Dense `35B`**, `IQ4_XS` weights alone occupy `~18.5+ GiB` (`>16,303 MiB`), forcing dense layer split offloading (`~5–12 tok/s` estimated drop vs `Symon 27B`'s `49.5 tok/s` 100%-GPU fit).
- **Commissioning Gate Before Any Adoption:**
  1. Verify official Hugging Face checkpoint license, exact architecture (Dense vs MoE), and native GGUF converter support in `llama.cpp`.
  2. Run `Symon-27B` vs `Qwen4-35B` candidate side-by-side inside isolated bench port (**zero impact to live port `9200` / `symon-stdio`**) using identical 12-task Arena + Open MCP tool-calling + reasoning + VRAM benchmarks.
  3. Require Founder + Finance sign-off if throughput vs quality tradeoffs alter token pricing.

---

## 4. Safe GPU Scheduling Rule
Live `symoneural.com` customer inference owns GPU priority. Check `nvidia-smi` and verify `deploy-react-flask.sh` cgroup isolation rules before launching local training jobs; pause training cleanly if thermal/VRAM contention threatens customer SLA.
