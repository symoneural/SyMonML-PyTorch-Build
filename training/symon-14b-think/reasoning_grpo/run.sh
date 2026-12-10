#!/usr/bin/env bash
# GRPO Verifiable-Reward Reasoning RL — Launcher stub
set -euo pipefail
GRPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${GRPO_DIR}/../../engines/transformer_torch" && pwd)"
cd "$GRPO_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env core
echo "========================================================================"
echo "symon-14b-think/reasoning_grpo · Verifiable-Reward Reasoning RL"
echo "Status   : [PLANNED] — follow checklist.md to unlock"
echo "Target   : symon-14b-think/reasoning_grpo/checkpoints/best.pt"
echo "========================================================================"
