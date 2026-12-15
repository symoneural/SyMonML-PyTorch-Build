# `training/` (`~/SymonStack/training`)

Model-first training & serving workspace on **SYMON** (`RTX 5070 Ti 16 GB`): **21 Symon model folders at the root** (`symon-27b` flagship + `10` LLM + `10` Imager & Vision tracks), backed by **6 shared runtime engines** (`../engine/training/`), live learning (`../engine/learning/`), shared held-out evaluation harnesses (`evals/`), and MinIO S3 artifact sync (`sync_artifacts.sh`).

```text
training/
├── symon-27b/             # Active commercial flagship QLoRA + IMatrix IQ4_XS track
├── symon-322m-instruct/   # First-party 322M LLM (pretrain/, sft/, align/, deploy/)
├── symon-0.5b-nano/       # Compact edge dense LLM recipe
├── symon-2b-bit/          # Native 1.58-bit ternary LLM recipe
├── symon-14b-core/        # Mid-size dense generalist LLM recipe
├── symon-14b-think/       # CoT reasoning + reasoning_grpo/
├── symon-14b-coder/       # Code + FIM ladder + code_lora/
├── symon-21b-a3.6b-pro/   # Sparse MoE + moe/
├── symon-8b-flow/         # Mamba-2 SSM hybrid LLM recipe
├── symon-12b-vision/      # Vision-Language multimodal LLM recipe
├── symon-7b-omni/         # Voice + Vision Omni LLM recipe
├── symon-sticker/         # [ASAP #1] Subject cutout + alpha matte -> seeds symon_vision_core.safetensors
├── symon-upscale/         # [ASAP #2] 2x super-resolution CNN (inherits symon_vision_core.safetensors)
├── symon-generate/        # [ASAP #3] Latent text->image -> seeds symon_{vae,unet}_core.safetensors
├── symon-restyle/         # [ASAP #4] Structure-controlled restyle (inherits diffusion core)
├── symon-restore/         # Residual NAF-UNet restoration (inherits symon_vision_core.safetensors)
├── symon-repair/          # Mask-conditioned inpainting (outside-mask bit-identical composite)
├── symon-read/            # Lightweight CTC OCR + uncertain-digit gate (not an LLM)
├── symon-describe/        # Grounded VLM caption/Q&A + unanswerable abstain
├── symon-inspect/         # Defect heatmap scorer (strict commercial MVTec exclusion)
├── symon-compare/         # Paired-image align & change detector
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
