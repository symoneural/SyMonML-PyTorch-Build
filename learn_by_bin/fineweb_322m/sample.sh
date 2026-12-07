#!/usr/bin/env bash
set -euo pipefail
SCOPE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$SCOPE_DIR"
source "$SCOPE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$SCOPE_DIR/sample_bin.py" --checkpoint "$SCOPE_DIR/fineweb_322m/checkpoints/best.pt" --temp 0.7 --max-tokens 250 "$@"
