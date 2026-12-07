#!/usr/bin/env bash
# Track 3 · Synthetic Textbook Distillation — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_docs/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 3 · Synthetic Textbook Distillation"
echo "Status   : [PLANNED] — follow learn_by_docs/synthetic_textbooks/checklist.md to unlock"
echo "Target   : `learn_by_docs/synthetic_textbooks/checkpoints/best.pt`"
echo "========================================================================"
