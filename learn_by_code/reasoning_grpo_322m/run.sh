#!/usr/bin/env bash
# Track 9 · GRPO Verifiable-Reward Reasoning RL — Self-healing launcher stub
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/learn_by_code/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 9 · GRPO Verifiable-Reward Reasoning RL"
echo "Status   : [PLANNED] — follow learn_by_code/reasoning_grpo_322m/checklist.md to unlock"
echo "Target   : `learn_by_code/reasoning_grpo_322m/checkpoints/best.pt` (`+15%` verifier `pass@1`)"
echo "========================================================================"
