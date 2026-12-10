#!/usr/bin/env bash
# Sparse 8× Top-2 Mixture-of-Experts — Launcher stub
set -euo pipefail
MOE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${MOE_DIR}/../../engines/transformer_torch" && pwd)"
cd "$MOE_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env core
echo "========================================================================"
echo "symon-21b-a3.6b-pro/moe · Sparse 8× Top-2 MoE Lab (~600M prototype)"
echo "Status   : [PLANNED] — follow checklist.md to unlock"
echo "Target   : symon-21b-a3.6b-pro/moe/checkpoints/best.pt"
echo "========================================================================"
