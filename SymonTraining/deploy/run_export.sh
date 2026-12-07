#!/usr/bin/env bash
# Standalone *.pt -> HuggingFace (Qwen3) & GGUF exporter launcher
set -euo pipefail
SCOPE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCOPE_DIR"
source "$SCOPE_DIR/env.sh"
ensure_env interaction
"$PYTHON_BIN" -u "$SCOPE_DIR/export_hf_and_gguf.py" "$@"
