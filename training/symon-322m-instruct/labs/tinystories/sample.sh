#!/usr/bin/env bash
set -euo pipefail
LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${LAB_DIR}/../../../engines/transformer_torch" && pwd)"
cd "$ENGINE_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$ENGINE_DIR/sample_bin.py" --checkpoint "$LAB_DIR/checkpoints/best.pt" "$@"
