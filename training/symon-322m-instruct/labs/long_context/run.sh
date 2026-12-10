#!/usr/bin/env bash
# Long-Context Mid-Training (1k → 4k RoPE) — Launcher stub
set -euo pipefail
LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${LAB_DIR}/../../../engines/transformer_torch" && pwd)"
cd "$LAB_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env core
echo "========================================================================"
echo "symon-322m-instruct/labs/long_context · 1k → 4k RoPE Mid-Training"
echo "Status   : [PLANNED] — follow checklist.md to unlock"
echo "Target   : symon-322m-instruct/labs/long_context/checkpoints/best.pt"
echo "========================================================================"
