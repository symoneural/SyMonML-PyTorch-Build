#!/usr/bin/env bash
# Standalone native OpenAI-compatible HTTP API server launcher for any *.pt checkpoint
set -euo pipefail
SCOPE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCOPE_DIR"
source "$SCOPE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$SCOPE_DIR/serve_api.py" "$@"
