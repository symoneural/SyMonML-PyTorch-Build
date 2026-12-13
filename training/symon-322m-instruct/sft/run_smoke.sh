#!/usr/bin/env bash
# Short 5-minute Chat SFT smoke test (100 steps, 2,000 dialogues, live samples every 25 steps)
set -euo pipefail
SFT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${SFT_DIR}/../../../engine/training/transformer_torch" && pwd)"
source "${ENGINE_DIR}/env.sh"
ensure_env prepare

run_with_sleep_inhibit "${PYTHON_BIN}" -u "${SFT_DIR}/train_sft.py" \
    --datasets "smoltalk,frozen_commercial" \
    --max-examples 2000 \
    --max-steps 100 \
    --micro-batch 4 --grad-accum 4 \
    --eval-every 25 --save-every 50 \
    --grad-ckpt \
    "$@"
