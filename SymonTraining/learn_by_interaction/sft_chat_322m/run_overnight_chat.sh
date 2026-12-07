#!/usr/bin/env bash
# ==============================================================================
# run_overnight_chat.sh — Fast ~5-6 Hr Pipeline (FineWeb 17k->18k -> Chat SFT -> GGUF)
# ==============================================================================
set -euo pipefail

SFT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRAINING_ROOT="$(cd "${SFT_DIR}/../.." && pwd)"
STACK_ROOT="$(cd "${TRAINING_ROOT}/.." && pwd)"

echo "=========================================================================="
echo " SYMONTRAINING OVERNIGHT CHAT PIPELINE (~5-6 HRS)"
echo "=========================================================================="

echo "[STAGE 1/3] Finishing FineWeb-Edu 322M WSD Cooldown (17,000 -> 18,000)..."
bash "${TRAINING_ROOT}/learn_by_bin/fineweb_322m/run_15k.sh"

echo "[STAGE 2/3] Full-Weight Assistant-Masked Chat SFT (3,000 steps)..."
bash "${SFT_DIR}/run_sft_full.sh" \
    --init-from "${TRAINING_ROOT}/learn_by_bin/fineweb_322m/checkpoints/best.pt"

echo "[STAGE 3/3] Exporting Chat SFT best.pt -> HuggingFace Qwen3 & GGUF..."
LLAMA_ARGS=()
if [[ -d "${STACK_ROOT}/engine/cpp/src/llama.cpp" ]]; then
    LLAMA_ARGS=(--llama-cpp-dir "${STACK_ROOT}/engine/cpp/src/llama.cpp")
fi
bash "${TRAINING_ROOT}/deploy/run_export.sh" \
    --checkpoint "${SFT_DIR}/checkpoints/best.pt" \
    --out-dir "${TRAINING_ROOT}/deploy/quant_serve_322m/exports/sft_chat_322m_hf" \
    "${LLAMA_ARGS[@]}"

echo "OVERNIGHT CHAT PIPELINE COMPLETE!"
