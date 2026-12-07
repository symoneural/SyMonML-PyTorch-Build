#!/usr/bin/env bash
# Track 12 · Direct Preference Optimization (DPO) — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_interaction/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 12 · Direct Preference Optimization (DPO)"
echo "Status   : [PLANNED] — follow learn_by_interaction/dpo_align_322m/checklist.md to unlock"
echo "Target   : `learn_by_interaction/dpo_align_322m/checkpoints/best.pt` (`margin > +0.5`, `acc > 65%`)"
echo "========================================================================"
