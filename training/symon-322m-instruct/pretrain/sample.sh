#!/usr/bin/env bash
set -euo pipefail
PRETRAIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${PRETRAIN_DIR}/../../../engine/training/transformer_torch" && pwd)"
cd "$ENGINE_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$ENGINE_DIR/sample_bin.py" --checkpoint "$PRETRAIN_DIR/checkpoints/best.pt" --temp 0.7 --max-tokens 250 "$@"
