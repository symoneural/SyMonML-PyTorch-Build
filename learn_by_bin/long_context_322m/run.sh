#!/usr/bin/env bash
# Track 6 · Long-Context Mid-Training (1k → 4k RoPE) — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_bin/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 6 · Long-Context Mid-Training (1k → 4k RoPE)"
echo "Status   : [PLANNED] — follow learn_by_bin/long_context_322m/checklist.md to unlock"
echo "Target   : `learn_by_bin/long_context_322m/checkpoints/best.pt` (`4,096` ctx, `ppl ≤ 24`)"
echo "========================================================================"
