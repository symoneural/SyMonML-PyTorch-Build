#!/usr/bin/env bash
# Track 2 · Custom Docs LoRA (.txt/.md Adaptation) — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_docs/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 2 · Custom Docs LoRA (.txt/.md Adaptation)"
echo "Status   : [PLANNED] — follow learn_by_docs/custom_docs_lora/checklist.md to unlock"
echo "Target   : `learn_by_docs/custom_docs_lora/checkpoints/adapter_best.pt` + merged `best.pt`"
echo "========================================================================"
