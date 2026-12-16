# `training/` (`~/SymonStack/training`)

Model-first training & serving workspace on **SYMON** (`RTX 5070 Ti 16 GB`): **3 Symon model folders at the root** (`symon-27b` flagship, `symon-322m-instruct`, `symon-14b-coder`), backed by the shared `transformer_torch` engine (`../engine/training/`), live learning (`../engine/learning/`), shared held-out evaluation harnesses (`evals/`), and MinIO S3 artifact sync (`sync_artifacts.sh`).

```text
training/
├── symon-27b/             # Active commercial flagship QLoRA + IMatrix IQ4_XS track
├── symon-322m-instruct/   # First-party 322M LLM (pretrain/, sft/, align/, deploy/)
├── symon-14b-coder/       # Code + FIM ladder + code_lora/
├── evals/                 # Shared held-out eval index & unified capability eval
├── docs/                  # Architecture guides, checklists, PDFs & receipts
├── registry.json          # Machine-readable catalog of registered Symon models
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

# Export symon-322m-instruct checkpoint -> Symon SafeTensors / GGUF
bash training/symon-322m-instruct/deploy/run.sh export

# Verify checkpoints & shards against MinIO S3
make sync-verify
```
