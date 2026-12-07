#!/usr/bin/env bash
# Track 11 · Full-Weight ChatML Instruction SFT — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_interaction/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 11 · Full-Weight ChatML Instruction SFT"
echo "Status   : [PLANNED] — follow learn_by_interaction/sft_chat_322m/checklist.md to unlock"
echo "Target   : `learn_by_interaction/sft_chat_322m/checkpoints/best.pt`"
echo "========================================================================"
