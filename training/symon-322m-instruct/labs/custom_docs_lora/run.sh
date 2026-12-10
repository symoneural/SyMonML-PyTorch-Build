#!/usr/bin/env bash
# Custom Docs LoRA (.txt/.md Adaptation) — Launcher stub
set -euo pipefail
LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${LAB_DIR}/../../../engines/transformer_torch" && pwd)"
cd "$LAB_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env core
echo "========================================================================"
echo "symon-322m-instruct/labs/custom_docs_lora · .txt/.md LoRA Adaptation"
echo "Status   : [PLANNED] — follow checklist.md to unlock"
echo "Target   : symon-322m-instruct/labs/custom_docs_lora/checkpoints/adapter_best.pt"
echo "========================================================================"
