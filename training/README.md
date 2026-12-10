# `training/` (`~/SymonStack/training`)

Model-first training & serving workspace on **SYMON** (`RTX 5070 Ti 16 GB`): **10 Symon model folders at the root**, backed by **4 shared runtime engines** (`engines/`), a shared held-out evaluation suite (`evals/`), and MinIO S3 artifact sync (`sync_artifacts.sh`).

```text
training/
├── symon-322m-instruct/   # Active first-party 322M model (pretrain/, sft/, align/, deploy/, labs/)
├── symon-0.5b-nano/       # Compact edge dense recipe
├── symon-2b-bit/          # Native 1.58-bit ternary recipe
├── symon-14b-core/        # Mid-size dense generalist recipe
├── symon-14b-think/       # CoT reasoning + reasoning_grpo/ lab
├── symon-14b-coder/       # Code + FIM + code_lora/ lab
├── symon-21b-a3.6b-pro/   # Sparse MoE + moe/ lab
├── symon-8b-flow/         # Mamba-2 SSM hybrid recipe
├── symon-12b-vision/      # Vision-Language multimodal recipe
├── symon-7b-omni/         # Voice + Vision Omni recipe
├── engines/               # 4 shared code/runtime engines (transformer_torch, bitnet_158, hybrid_mamba, multimodal_omni)
├── evals/                 # Shared held-out chat/code/non-overlap eval index
├── docs/                  # Architecture guides, checklists, PDFs & receipts
├── registry.json          # Machine-readable catalog of all 10 Symon models
├── sync_artifacts.sh      # Native MinIO S3 sync (`push | pull | verify | list`)
├── test_all.py            # End-to-end layout, CUDA, engine & model-registry test suite
└── Makefile
```

## Quick Native Commands

```bash
# Run full layout, CUDA, engine, export, and registry tests
make test-training

# Resume / run symon-322m-instruct Chat SFT
bash training/symon-322m-instruct/sft/run.sh smoke

# Export symon-322m-instruct checkpoint -> HF Qwen3 / GGUF
bash training/symon-322m-instruct/deploy/run.sh export

# Verify checkpoints & shards against MinIO S3
make sync-verify
```
