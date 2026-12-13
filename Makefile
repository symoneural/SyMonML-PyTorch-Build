# =============================================================================
# SyMoNeuRaL SymonStack — Unified Root Command Hub
# =============================================================================
# Run `make` or `make help` from /home/google/SymonStack for all commands.
SHELL := /usr/bin/env bash
STACK_ROOT := $(CURDIR)
PY := $(if $(wildcard $(STACK_ROOT)/.venv/bin/python),$(STACK_ROOT)/.venv/bin/python,python3)
PNPM := $(shell if [ -x /usr/local/lib/node_modules/pnpm/bin/pnpm.mjs ] || [ -f /usr/local/lib/node_modules/pnpm/bin/pnpm.mjs ]; then echo "/usr/local/bin/node /usr/local/lib/node_modules/pnpm/bin/pnpm.mjs"; elif command -v pnpm >/dev/null 2>&1; then echo "pnpm"; else echo "corepack pnpm@10.15.0"; fi)

.PHONY: help status ports start restart stop logs gpu-status \
        build-web build-cpp install-deps \
        test test-stack test-training test-unit test-preflight \
        visual-check visual-asap-dry \
        sync-verify sync-push sync-pull sync-cloud sync-cloud-dryrun \
        cloud-status cloud-guard cloud-verify cloud-catalog eng-preflight \
        factory-start factory-stop factory-pause factory-resume factory-status factory-run-once factory-queue factory-install \
        mining-start mining-stop mining-pause mining-resume mining-status mining-run-once mining-queue mining-profitability \
        train-sft-smoke train-sft-full train-overnight train-2day export-gguf \
        set-password stripe-setup

help:
	@echo "========================================================================="
	@echo " SyMoNeuRaL SymonStack — Unified Launcher & Operations Hub"
	@echo "========================================================================="
	@echo " Stack & Services:"
	@echo "   make status           Live ports, user systemd services & GPU VRAM"
	@echo "   make ports            Port & UP/DOWN table (scripts/ports.sh)"
	@echo "   make start            Run stack interactively in foreground (scripts/start_stack.sh)"
	@echo "   make restart          Restart systemd --user symonstack.service"
	@echo "   make stop             Stop systemd --user symonstack.service"
	@echo "   make logs             Tail last 60 lines of symonstack.service journal"
	@echo "   make gpu-status       Show NVIDIA/AMD display compute mode"
	@echo ""
	@echo " Build & Environment:"
	@echo "   make install-deps     Install/update unified Python deps into .venv"
	@echo "   make build-web        Build React/Vite frontend into portal/web/dist/"
	@echo "   make build-cpp        Build native CUDA sm_120a llama-server & llama-quantize"
	@echo ""
	@echo " Verification & Tests:"
	@echo "   make test             Run ALL 4 suites (training + stack + unit + preflight)"
	@echo "   make test-stack       Run tests/verify_stack.py (7/7)"
	@echo "   make test-training    Run training/test_all.py (11/11)"
	@echo "   make test-unit        Run tests/ Python unit suite (unittest discover)"
	@echo "   make test-preflight   Run scripts/test-preflight.sh (23 tests)"
	@echo "   make visual-check     Run CPU-safe Imager+Vision engine unit checks"
	@echo ""
	@echo " MinIO S3 Artifacts (local/symon-model-training + symoncloud off-disk):"
	@echo "   make sync-verify      SHA-256 verify all local artifacts vs MinIO"
	@echo "   make sync-push        Push new local artifacts to MinIO (safe; FORCE=1 overwrites)"
	@echo "   make sync-pull        Restore artifacts from MinIO"
	@echo "   make sync-cloud-dryrun Preview off-disk rclone mirror -> symoncloud:"
	@echo "   make sync-cloud       Mirror checkpoints/exports off-disk -> symoncloud:"
	@echo ""
	@echo " Training & Export:"
	@echo "   make train-sft-smoke  100-step Chat SFT smoke test (~3 min)"
	@echo "   make train-sft-full   3,000-step Chat SFT on 60k dialogues (~3.5 hr)"
	@echo "   make train-overnight  FineWeb cooldown + Chat SFT + HF/GGUF export"
	@echo "   make train-2day       Extended FineWeb + 4k Chat SFT + HF/GGUF export"
	@echo "   make export-gguf      Export fineweb_322m/checkpoints/best.pt -> HF & GGUF"
	@echo ""
	@echo " Admin & Billing:"
	@echo "   make set-password     Interactive owner/admin password & invite helper"
	@echo "   make stripe-setup     Run Stripe Sandbox product/price setup CLI"
	@echo "========================================================================="

ports:
	@bash "$(STACK_ROOT)/scripts/ports.sh"

status:
	@bash "$(STACK_ROOT)/scripts/ports.sh"
	@echo ""
	@echo "=== User Services ==="
	@systemctl --user is-active minio.service symonstack.service antigravity-cli-daemon.service || true
	@echo "=== GPU ==="
	@nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu --format=csv,noheader || true

start:
	@bash "$(STACK_ROOT)/scripts/start_stack.sh"

restart:
	@systemctl --user restart symonstack.service
	@sleep 2
	@bash "$(STACK_ROOT)/scripts/ports.sh"

stop:
	@systemctl --user stop symonstack.service

logs:
	@journalctl --user -u symonstack.service -n 60 --no-pager

gpu-status:
	@gpu-compute status

install-deps:
	@"$(PY)" -m pip install -r "$(STACK_ROOT)/requirements.txt"

build-web:
	@if [ ! -f "$(STACK_ROOT)/portal/web/node_modules/vite/bin/vite.js" ]; then $(PNPM) --dir "$(STACK_ROOT)/portal/web" install --frozen-lockfile; fi
	@(cd "$(STACK_ROOT)/portal/web" && /usr/local/bin/node ./node_modules/vite/bin/vite.js build)

build-cpp:
	@bash "$(STACK_ROOT)/engine/cpp/build_llama_server.sh"

test-training:
	@"$(PY)" "$(STACK_ROOT)/training/test_all.py"

test-stack:
	@"$(PY)" "$(STACK_ROOT)/tests/verify_stack.py"

test-unit:
	@"$(PY)" -m unittest discover -s "$(STACK_ROOT)/tests" -p 'test_*.py'

test-preflight:
	@bash "$(STACK_ROOT)/scripts/test-preflight.sh"

visual-check:
	@"$(PY)" -m unittest "$(STACK_ROOT)/tests/test_visual_engines.py" -v

visual-asap-dry:
	@for mid in symon-sticker symon-upscale symon-generate symon-restyle; do \
		SYMON_TRAINING_DEVICE=cpu bash "$(STACK_ROOT)/scripts/symon_model_ops.sh" "$${mid}" preflight && \
		SYMON_TRAINING_DEVICE=cpu bash "$(STACK_ROOT)/scripts/symon_model_ops.sh" "$${mid}" train check || exit 1; \
	done

test: test-training test-stack test-unit test-preflight

sync-verify:
	@bash "$(STACK_ROOT)/training/sync_artifacts.sh" verify

sync-push:
	@bash "$(STACK_ROOT)/training/sync_artifacts.sh" push

sync-pull:
	@bash "$(STACK_ROOT)/training/sync_artifacts.sh" pull

sync-cloud-dryrun:
	@bash "$(STACK_ROOT)/training/sync_artifacts.sh" cloud-dry-run

sync-cloud:
	@bash "$(STACK_ROOT)/training/sync_artifacts.sh" cloud

train-sft-smoke:
	@bash "$(STACK_ROOT)/training/symon-322m-instruct/sft/run.sh" smoke

train-sft-full:
	@bash "$(STACK_ROOT)/training/symon-322m-instruct/sft/run.sh" full

train-overnight:
	@bash "$(STACK_ROOT)/training/symon-322m-instruct/sft/run.sh" overnight

train-2day:
	@bash "$(STACK_ROOT)/training/symon-322m-instruct/sft/run.sh" 2day

export-gguf:
	@bash "$(STACK_ROOT)/training/symon-322m-instruct/deploy/run.sh" export

set-password:
	@bash "$(STACK_ROOT)/engine/api/set_password.sh"

stripe-setup:
	@bash "$(STACK_ROOT)/engine/api/stripe_setup.sh" --sandbox

cloud-status:
	@bash "$(STACK_ROOT)/scripts/symoncloud_storage.sh" status

cloud-guard:
	@bash "$(STACK_ROOT)/scripts/symoncloud_storage.sh" guard --require-cloud

cloud-verify:
	@bash "$(STACK_ROOT)/scripts/symoncloud_storage.sh" verify

cloud-catalog:
	@bash "$(STACK_ROOT)/scripts/symoncloud_storage.sh" catalog

eng-preflight:
	@bash "$(STACK_ROOT)/scripts/engineering_preflight.sh"

factory-start:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" start

factory-stop:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" stop

factory-pause:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" pause

factory-resume:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" resume

factory-status:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" status

factory-run-once:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" run-once

factory-queue:
	@bash "$(STACK_ROOT)/scripts/symon_app_factory.sh" queue

factory-install:
	@bash "$(STACK_ROOT)/scripts/install_ios_portfolio.sh"

mining-start:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" start

mining-stop:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" stop

mining-pause:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" pause

mining-resume:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" resume

mining-status:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" status

mining-run-once:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" run-once

mining-queue:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" queue

mining-profitability:
	@bash "$(STACK_ROOT)/scripts/symon_mining_rd.sh" profitability
