#!/usr/bin/env bash
# Track 8 · Code & Fill-in-the-Middle LoRA — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_code/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 8 · Code & Fill-in-the-Middle LoRA"
echo "Status   : [PLANNED] — follow learn_by_code/code_lora_322m/checklist.md to unlock"
echo "Target   : `learn_by_code/code_lora_322m/checkpoints/adapter_best.pt` + merged `best.pt`"
echo "========================================================================"
