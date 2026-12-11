# `training/` (`~/SymonStack/training`)

Model-first training & serving workspace on **SYMON** (`RTX 5070 Ti 16 GB`): **20 Symon model folders at the root** (`10` LLM + `10` Imager & Vision), backed by **6 shared runtime engines** (`engines/`), shared held-out evaluation harnesses (`evals/`), and MinIO S3 artifact sync (`sync_artifacts.sh`).

```text
training/
├── symon-322m-instruct/   # Active first-party 322M LLM (pretrain/, sft/, align/, deploy/, labs/)
├── symon-0.5b-nano/       # Compact edge dense LLM recipe
├── symon-2b-bit/          # Native 1.58-bit ternary LLM recipe
├── symon-14b-core/        # Mid-size dense generalist LLM recipe
├── symon-14b-think/       # CoT reasoning + reasoning_grpo/ lab
├── symon-14b-coder/       # Code + FIM + code_lora/ lab
├── symon-21b-a3.6b-pro/   # Sparse MoE + moe/ lab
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
├── engines/               # 6 shared engines (transformer_torch, bitnet_158, hybrid_mamba, multimodal_omni, vision_cnn, latent_diffusion)
├── evals/                 # Shared held-out eval index
├── docs/                  # Architecture guides, checklists, PDFs & receipts
├── registry.json          # Machine-readable catalog of all 20 Symon models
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
