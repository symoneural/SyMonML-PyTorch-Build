# Symon 27B (`symon-27b`)

Commercial flagship language model for **SymonStack**, derived from `Apache-2.0` `Qwen/Qwen3.8-27B` via 4-bit NF4 QLoRA supervised fine-tuning, CPU BF16 merge, and `llama.cpp` IMatrix `IQ4_XS` quantization.

## Layout

| Path | Role | Tracked in Git |
| :--- | :--- | :---: |
| [finetune_symon27b.py](finetune_symon27b.py) | NF4 QLoRA SFT -> BF16 merge -> GGUF + IMatrix `IQ4_XS` export | Yes |
| [data/symon_27b_sft.jsonl](data/symon_27b_sft.jsonl) | Sanitized SyMoNeuRaL identity, Sigils, skills & tool-honesty SFT corpus | Yes |
| [benchmark_symon27b.py](benchmark_symon27b.py) | Commercial 12-task commissioning + identity/reasoning gate | Yes |
| [benchmark_open_mcp.py](benchmark_open_mcp.py) | Open MCP end-to-end tool execution benchmark | Yes |
| [benchmark_transports_and_sdks.py](benchmark_transports_and_sdks.py) | Hybrid `uds` + `stdio` vs HTTP & SDK runtime benchmarks | Yes |
| [benchmark_uds_hybrid.py](benchmark_uds_hybrid.py) | Unix Domain Socket latency & throughput suite | Yes |
| [benchmark_ultra_and_fair_queue.py](benchmark_ultra_and_fair_queue.py) | Ultra reasoning lane (`1.5x`) & queue fairness benchmarks | Yes |
| [stress_test_commercial.py](stress_test_commercial.py) | Multi-user commercial stress benchmark | Yes |
| `checkpoints/`, `exports/`, `runs/` | Local adapters, IMatrix `.imatrix`, GGUFs (`Symon-27B-IQ4_XS.gguf`) | No (`.gitignore` + MinIO) |

## Reproduction

```bash
# 1. Restore base checkpoint & run QLoRA + IMatrix export (requires RTX 5070 Ti / 16GB+ CUDA)
.venv/bin/python training/symon-27b/finetune_symon27b.py

# 2. Verify commissioned runtime gates
.venv/bin/python training/symon-27b/benchmark_symon27b.py
```

Measured local `commissioning_report.json` (`engine/cpp/build/bin/symon-stdio` + `Symon-27B-IQ4_XS.gguf`): `12/12` code/reasoning gates passed (`49.52 tok/s` mean generation, `0.153s` direct TTFT, `14,846 MiB` VRAM).
