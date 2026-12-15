#!/usr/bin/env bash
# First-Party Commercial Symon-322M-Coder SFT Launcher
# Uses 100% first-party base weights + Apache-2.0 / CC-BY-4.0 datasets only.
# Usage:
#   bash run_coder_sft.sh smoke   # ~25-step GPU verification in isolated smoke dir
#   bash run_coder_sft.sh run     # Full 4,000-step commercial Symon-322M-Coder SFT
set -euo pipefail

SFT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODEL_DIR="$(cd "${SFT_DIR}/.." && pwd)"
ENGINE_DIR="$(cd "${MODEL_DIR}/../../engine/training/transformer_torch" && pwd)"
source "${ENGINE_DIR}/env.sh"
ensure_env prepare

MODE="${1:-run}"
shift || true

LONG_CTX_CKPT="${MODEL_DIR}/labs/long_context/checkpoints/best.pt"
PRETRAIN_CKPT="${MODEL_DIR}/pretrain/checkpoints/best.pt"
INIT_CKPT="$PRETRAIN_CKPT"
if [[ -f "$LONG_CTX_CKPT" ]]; then
    INIT_CKPT="$LONG_CTX_CKPT"
fi

if [[ "$MODE" == "smoke" ]]; then
    RUN_DIR="${SFT_DIR}/runs/coder-smoke"
    mkdir -p "$RUN_DIR"
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${SFT_DIR}/train_sft.py" \
        --mode coder \
        --model-name "Symon-322M-Coder-Smoke" \
        --init-from "${INIT_CKPT}" \
        --checkpoint-dir "${RUN_DIR}/checkpoints" \
        --cache-path "${RUN_DIR}/sft_coder_smoke_cache.pt" \
        --datasets "frozen_commercial,opencodeinstruct" \
        --max-examples 800 \
        --max-steps 20 \
        --micro-batch 2 \
        --grad-accum 4 \
        --eval-every 10 \
        --save-every 10 \
        --grad-ckpt \
        "$@"
    exit 0
fi

if [[ "$MODE" == "run" ]]; then
    CKPT_DIR="${SFT_DIR}/runs/symon-322m-coder/checkpoints"
    mkdir -p "${CKPT_DIR}"
    RESUME_ARGS=()
    if [[ -f "${CKPT_DIR}/latest.pt" ]]; then
        RESUME_ARGS=(--resume)
    fi
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${SFT_DIR}/train_sft.py" \
        --mode coder \
        --model-name "Symon-322M-Coder" \
        --init-from "${INIT_CKPT}" \
        --checkpoint-dir "${CKPT_DIR}" \
        --cache-path "${SFT_DIR}/data/sft_coder_4k_cache.pt" \
        --datasets "opencodeinstruct,smoltalk,oasst2,frozen_commercial" \
        --max-examples 90000 \
        --max-steps 6500 \
        --micro-batch 1 \
        --grad-accum 32 \
        --max-lr 5e-5 \
        --min-lr 5e-6 \
        --warmup-steps 150 \
        --eval-every 250 \
        --save-every 250 \
        --patience-evals 0 \
        --grad-ckpt \
        "${RESUME_ARGS[@]}" \
        "$@"
    exit 0
fi

echo "Usage: $0 [smoke|run] [extra train_sft.py args]" >&2
exit 2
