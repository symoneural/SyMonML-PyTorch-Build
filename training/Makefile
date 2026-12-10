# =============================================================================
# Symon Training Makefile
# =============================================================================
SHELL := /usr/bin/env bash

ENGINE := engines/transformer_torch
M322   := symon-322m-instruct

.PHONY: help preflight test test-all pdfs tensorboard \
        train-tiny sample-tiny \
        train-tinystories train-tinystories-2k sample-tinystories \
        train-fineweb train-fineweb-14k train-fineweb-10k train-fineweb-8k sample-fineweb \
        live-teach export-hf serve-api

help:
	@echo "Symon Training — 20 Model Folders (10 LLM + 10 Imager/Vision) + 6 Engines + Evals:"
	@echo "  make test-all             Run full verification suite (test_all.py)"
	@echo "  make test                 Run CUDA regression suite ($(ENGINE)/test_sanity.py)"
	@echo "  make preflight            3-step RTX 5070 Ti VRAM & tok/s check (mb=9)"
	@echo "  make pdfs                 Rebuild BOTH illustrated PDFs in docs/"
	@echo "  make tensorboard          Launch TensorBoard across $(M322)/pretrain/runs"
	@echo "  make train-fineweb        FineWeb-Edu 322M max-VRAM 15.3 GiB (mb=9 x 14)"
	@echo "  make train-fineweb-14k    FineWeb-Edu 322M standard 14.4 GiB (mb=8 x 16)"
	@echo "  make train-fineweb-10k    FineWeb-Edu 322M dual-monitor 9.8 GiB (mb=4 x 32)"
	@echo "  make train-fineweb-8k     FineWeb-Edu 322M low-VRAM 8.0 GiB (--grad-ckpt)"
	@echo "  make sample-fineweb       Sample FineWeb-Edu 322M (0.65 GB VRAM)"
	@echo "  make live-teach           Interactive human-in-the-loop teaching"
	@echo "  make export-hf            Export *.pt -> HuggingFace (Qwen3) & GGUF"
	@echo "  make serve-api            Serve *.pt directly as OpenAI HTTP API"

preflight:
	source $(ENGINE)/env.sh && ensure_env core && "$$PYTHON_BIN" -u $(ENGINE)/transformer_322m.py --micro-batch 9 --no-ckpt --compile

test-all:
	source $(ENGINE)/env.sh && ensure_env core && "$$PYTHON_BIN" test_all.py

test:
	source $(ENGINE)/env.sh && ensure_env core && "$$PYTHON_BIN" $(ENGINE)/test_sanity.py

pdfs:
	source $(ENGINE)/env.sh && ensure_env pdf && \
		"$$PYTHON_BIN" docs/build_visual_guide_pdf.py && \
		"$$PYTHON_BIN" docs/build_roadmap_pdf.py && \
		"$$PYTHON_BIN" docs/build_brief_pdf.py && \
		"$$PYTHON_BIN" docs/build_visual_brief_pdf.py

tensorboard:
	source $(ENGINE)/env.sh && ensure_env bin && "$$PYTHON_BIN" -m tensorboard.main --logdir $(M322)/pretrain/runs

train-tiny:
	bash $(M322)/labs/tiny_shakespeare/train.sh

sample-tiny:
	bash $(M322)/labs/tiny_shakespeare/sample.sh

train-tinystories:
	bash $(M322)/labs/tinystories/run_smoke.sh

train-tinystories-2k:
	bash $(M322)/labs/tinystories/run_2k.sh

sample-tinystories:
	bash $(M322)/labs/tinystories/sample.sh

train-fineweb:
	bash $(M322)/pretrain/run_15k.sh

train-fineweb-14k:
	bash $(M322)/pretrain/run_14k.sh

train-fineweb-10k:
	bash $(M322)/pretrain/run_10k.sh

train-fineweb-8k:
	bash $(M322)/pretrain/run_8k.sh

sample-fineweb:
	bash $(M322)/pretrain/sample.sh

live-teach:
	bash $(M322)/align/run_live_teach.sh --telemetry

export-hf:
	source $(ENGINE)/env.sh && ensure_env interaction && "$$PYTHON_BIN" $(ENGINE)/export_hf_and_gguf.py

serve-api:
	source $(ENGINE)/env.sh && ensure_env interaction && "$$PYTHON_BIN" $(ENGINE)/serve_api.py
