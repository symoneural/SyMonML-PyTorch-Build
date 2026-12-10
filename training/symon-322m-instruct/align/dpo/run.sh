#!/usr/bin/env bash
# Track 12 · Direct Preference Optimization (DPO) — Launcher stub
set -euo pipefail
DPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${DPO_DIR}/../../../engines/transformer_torch" && pwd)"
cd "$DPO_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env core
echo "========================================================================"
echo "Track 12 · Direct Preference Optimization (DPO)"
echo "Status   : [PLANNED] — follow symon-322m-instruct/align/dpo/checklist.md to unlock"
echo "Target   : symon-322m-instruct/align/dpo/checkpoints/best.pt (margin > +0.5, acc > 65%)"
echo "========================================================================"
