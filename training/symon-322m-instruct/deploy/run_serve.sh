#!/usr/bin/env bash
# Standalone native OpenAI-compatible HTTP API server launcher for any *.pt checkpoint
set -euo pipefail
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${DEPLOY_DIR}/../../../engine/training/transformer_torch" && pwd)"
cd "$DEPLOY_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$ENGINE_DIR/serve_api.py" "$@"
