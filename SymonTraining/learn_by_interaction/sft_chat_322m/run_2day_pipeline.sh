#!/usr/bin/env bash
# ==============================================================================
# run_2day_pipeline.sh — Unattended Multi-Stage 24-48 Hr Training Pipeline
# ==============================================================================
# Designed to run while you are away (24-48 hrs) in headless AMD GPU compute mode:
#   Stage 1 (~1.1 hr) : Finish FineWeb-Edu 322M WSD cooldown (17,000 -> 18,000)
#   Stage 2 (~22 hr)  : Extended FineWeb-Edu 322M pretraining (18,000 -> 36,000, ~2.3B more tok)
#   Stage 3 (~4.5 hr) : Full-weight Assistant-Masked Chat SFT (4,000 steps on smoltalk+ultrachat+alpaca)
#   Stage 4 (~1 min)  : Auto-export Chat SFT best.pt -> HuggingFace Qwen3 + Q8_0 / Q4_K_M GGUFs
# ==============================================================================
set -euo pipefail

SFT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAINING_ROOT="$(cd "${SFT_DIR}/../.." && pwd)"
STACK_ROOT="$(cd "${TRAINING_ROOT}/.." && pwd)"

echo "=========================================================================="
echo " SYMONTRAINING 2-DAY AUTOMATED PIPELINE (PRETRAIN -> CHAT SFT -> GGUF)"
echo "=========================================================================="

echo ""
echo "[STAGE 1/4] Finishing FineWeb-Edu 322M WSD Cooldown (17,000 -> 18,000)..."
bash "${TRAINING_ROOT}/learn_by_bin/fineweb_322m/run_15k.sh"

echo ""
echo "[STAGE 2/4] Extended FineWeb-Edu 322M Pretraining (18,000 -> 36,000, ~2.3B tokens)..."
bash "${TRAINING_ROOT}/learn_by_bin/fineweb_322m/run_15k.sh" --max-steps 36000 --decay-steps 3600

echo ""
echo "[STAGE 3/4] Full-Weight Assistant-Masked Chat Instruction SFT (4,000 steps)..."
bash "${SFT_DIR}/run_sft_full.sh" \
    --init-from "${TRAINING_ROOT}/learn_by_bin/fineweb_322m/checkpoints/best.pt" \
    --max-examples 80000 \
    --max-steps 4000 \
    --eval-every 200 \
    --save-every 250

echo ""
echo "[STAGE 4/4] Exporting Chat SFT best.pt -> HuggingFace Qwen3 & GGUF..."
LLAMA_ARGS=()
if [[ -d "${STACK_ROOT}/engine/cpp/src/llama.cpp" ]]; then
    LLAMA_ARGS=(--llama-cpp-dir "${STACK_ROOT}/engine/cpp/src/llama.cpp")
fi
bash "${TRAINING_ROOT}/deploy/run_export.sh" \
    --checkpoint "${SFT_DIR}/checkpoints/best.pt" \
    --out-dir "${TRAINING_ROOT}/deploy/quant_serve_322m/exports/sft_chat_322m_hf" \
    "${LLAMA_ARGS[@]}"

echo ""
echo "=========================================================================="
echo " 2-DAY PIPELINE COMPLETE! Hot-swap sft_chat_322m/best.pt in /symontraining"
echo "=========================================================================="
