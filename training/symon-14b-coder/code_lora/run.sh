#!/usr/bin/env bash
# Code & Fill-in-the-Middle LoRA — Launcher stub
set -euo pipefail
CODE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${CODE_DIR}/../../engines/transformer_torch" && pwd)"
cd "$CODE_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env core
echo "========================================================================"
echo "symon-14b-coder/code_lora · Code & FIM LoRA Adaptation"
echo "Status   : [PLANNED] — follow checklist.md to unlock"
echo "Target   : symon-14b-coder/code_lora/checkpoints/adapter_best.pt"
echo "========================================================================"
