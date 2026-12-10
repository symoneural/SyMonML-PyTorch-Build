#!/usr/bin/env bash
# Interactive live teaching launcher for symon-322m-instruct
set -euo pipefail
ALIGN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${ALIGN_DIR}/../../engines/transformer_torch" && pwd)"
cd "$ALIGN_DIR"

source "$ENGINE_DIR/env.sh"
ensure_env interaction 8000

"$PYTHON_BIN" -u "$ENGINE_DIR/live_teach.py" \
  --checkpoint "$ALIGN_DIR/../pretrain/checkpoints/best.pt" \
  --sessions-dir "$ALIGN_DIR/sessions" \
  --save-dir "$ALIGN_DIR/checkpoints" \
  "$@"
