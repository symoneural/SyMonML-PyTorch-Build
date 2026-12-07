# =============================================================================
# SymonModelTraining — Standalone Scope Makefile
# =============================================================================
# Every folder (learn_by_docs, learn_by_bin, learn_by_code, learn_by_interaction,
# deploy) is 100% standalone and runnable independently with zero shared/ coupling.
SHELL := /usr/bin/env bash

.PHONY: help preflight test test-all pdfs tensorboard \
        train-tiny sample-tiny \
        train-tinystories train-tinystories-2k sample-tinystories \
        train-fineweb train-fineweb-14k train-fineweb-10k train-fineweb-8k sample-fineweb \
        live-teach export-hf serve-api

help:
	@echo "SymonModelTraining — 5 Truly Standalone Work Scopes + docs/:"
	@echo "  make test-all             Run FULL 10-part standalone & end-to-end verification suite"
	@echo "  make test                 Run 5-test CUDA regression suite (learn_by_bin/test_sanity.py)"
	@echo "  make preflight            3-step RTX 5070 Ti VRAM & tok/s check (mb=9)"
	@echo "  make pdfs                 Rebuild BOTH illustrated PDFs in docs/"
	@echo "  make tensorboard          Launch TensorBoard across learn_by_bin/*/runs"
	@echo ""
	@echo "1. Learn By Docs (learn_by_docs/ — standalone):"
	@echo "  make train-tiny           Train 10.75M TinyShakespeare (~30s)"
	@echo "  make sample-tiny          Sample 10.75M TinyShakespeare (96 MB VRAM)"
	@echo ""
	@echo "2. Learn By Bin (learn_by_bin/ — standalone):"
	@echo "  make train-tinystories    TinyStories 100-step smoke test"
	@echo "  make train-tinystories-2k TinyStories 2,000-step resume"
	@echo "  make sample-tinystories   Sample TinyStories 322M (0.65 GB VRAM)"
	@echo "  make train-fineweb        FineWeb-Edu 322M max-VRAM 15.3 GiB (mb=9 x 14)"
	@echo "  make train-fineweb-14k    FineWeb-Edu 322M standard 14.4 GiB (mb=8 x 16)"
	@echo "  make train-fineweb-10k    FineWeb-Edu 322M dual-monitor 9.8 GiB (mb=4 x 32)"
	@echo "  make train-fineweb-8k     FineWeb-Edu 322M low-VRAM 8.0 GiB (--grad-ckpt)"
	@echo "  make sample-fineweb       Sample FineWeb-Edu 322M (0.65 GB VRAM)"
	@echo ""
	@echo "3. Learn By Interaction (learn_by_interaction/ — standalone):"
	@echo "  make live-teach           Talk, show screen/cam/voice, teach live & update checkpoints"
	@echo ""
	@echo "4. Deploy (deploy/ — standalone):"
	@echo "  make export-hf            Export *.pt -> HuggingFace (Qwen3) & GGUF"
	@echo "  make serve-api            Serve *.pt directly as OpenAI HTTP API (port 8000)"

preflight:
	source learn_by_bin/env.sh && ensure_env core && "$$PYTHON_BIN" -u learn_by_bin/transformer_322m.py --micro-batch 9 --no-ckpt --compile

test-all:
	source learn_by_bin/env.sh && ensure_env core && "$$PYTHON_BIN" test_all.py

test:
	source learn_by_bin/env.sh && ensure_env core && "$$PYTHON_BIN" learn_by_bin/test_sanity.py

pdfs:
	source learn_by_bin/env.sh && ensure_env pdf && \
		"$$PYTHON_BIN" docs/build_visual_guide_pdf.py && \
		"$$PYTHON_BIN" docs/build_roadmap_pdf.py

tensorboard:
	source learn_by_bin/env.sh && ensure_env bin && "$$PYTHON_BIN" -m tensorboard.main --logdir learn_by_bin

train-tiny:
	bash learn_by_docs/tiny_shakespeare/train.sh

sample-tiny:
	bash learn_by_docs/tiny_shakespeare/sample.sh

train-tinystories:
	bash learn_by_bin/tinystories_322m/run_smoke.sh

train-tinystories-2k:
	bash learn_by_bin/tinystories_322m/run_2k.sh

sample-tinystories:
	bash learn_by_bin/tinystories_322m/sample.sh

train-fineweb:
	bash learn_by_bin/fineweb_322m/run_15k.sh

train-fineweb-14k:
	bash learn_by_bin/fineweb_322m/run_14k.sh

train-fineweb-10k:
	bash learn_by_bin/fineweb_322m/run_10k.sh

train-fineweb-8k:
	bash learn_by_bin/fineweb_322m/run_8k.sh

sample-fineweb:
	bash learn_by_bin/fineweb_322m/sample.sh

live-teach:
	bash learn_by_interaction/run_live_teach.sh --telemetry

export-hf:
	source deploy/env.sh && ensure_env interaction && "$$PYTHON_BIN" deploy/export_hf_and_gguf.py

serve-api:
	source deploy/env.sh && ensure_env interaction && "$$PYTHON_BIN" deploy/serve_api.py
