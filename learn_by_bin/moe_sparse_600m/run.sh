#!/usr/bin/env bash
# Track 7 · Sparse 8× Top-2 Mixture-of-Experts (~600M) — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_bin/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 7 · Sparse 8× Top-2 Mixture-of-Experts (~600M)"
echo "Status   : [PLANNED] — follow learn_by_bin/moe_sparse_600m/checklist.md to unlock"
echo "Target   : `learn_by_bin/moe_sparse_600m/checkpoints/best.pt` (`val_loss ≤ 2.95`, balanced routing)"
echo "========================================================================"
