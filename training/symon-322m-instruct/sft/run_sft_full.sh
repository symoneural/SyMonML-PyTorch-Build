#!/usr/bin/env bash
# Full High-Quality Chat SFT (~3-4 hrs): 60,000 dialogues, 3,000 assistant-masked steps
set -euo pipefail
SFT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${SFT_DIR}/../../../engine/training/transformer_torch" && pwd)"
source "${ENGINE_DIR}/env.sh"
ensure_env prepare

run_with_sleep_inhibit "${PYTHON_BIN}" -u "${SFT_DIR}/train_sft.py" \
    --datasets "smoltalk,opencodeinstruct,frozen_commercial" \
    --max-examples 60000 \
    --max-steps 3000 \
    --micro-batch 4 --grad-accum 8 \
    --max-lr 5e-5 --min-lr 5e-6 --warmup-steps 100 \
    --eval-every 200 --save-every 250 \
    --grad-ckpt \
    "$@"
