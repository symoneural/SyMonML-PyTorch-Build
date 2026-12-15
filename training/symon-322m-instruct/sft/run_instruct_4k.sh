#!/usr/bin/env bash
# First-Party Commercial Symon-322M-Instruct (4K Shared Trunk) SFT Launcher
# Trains general chat, instruction, and coding fluency off the shared 4K long-context trunk.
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

if [[ "$MODE" == "run" ]]; then
    CKPT_DIR="${SFT_DIR}/runs/symon-322m-instruct-4k/checkpoints"
    mkdir -p "${CKPT_DIR}"
    RESUME_ARGS=()
    if [[ -f "${CKPT_DIR}/latest.pt" ]]; then
        RESUME_ARGS=(--resume)
    fi
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${SFT_DIR}/train_sft.py" \
        --mode chat \
        --model-name "Symon-322M-Instruct-4K" \
        --init-from "${INIT_CKPT}" \
        --checkpoint-dir "${CKPT_DIR}" \
        --cache-path "${SFT_DIR}/data/sft_instruct_4k_cache.pt" \
        --datasets "smoltalk,oasst2,aya,opencodeinstruct,frozen_commercial" \
        --max-examples 85000 \
        --max-steps 5500 \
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

echo "Usage: $0 [run] [extra train_sft.py args]" >&2
exit 2
