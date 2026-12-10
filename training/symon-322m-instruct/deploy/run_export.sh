#!/usr/bin/env bash
# Standalone *.pt -> HuggingFace (Qwen3) & GGUF exporter launcher
set -euo pipefail
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${DEPLOY_DIR}/../../engines/transformer_torch" && pwd)"
cd "$DEPLOY_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$ENGINE_DIR/export_hf_and_gguf.py" "$@"
