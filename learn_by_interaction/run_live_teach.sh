#!/usr/bin/env bash
# Standalone LearnByInteraction launcher — works even if this folder is copied by itself!
set -euo pipefail
SCOPE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCOPE_DIR"

source "$SCOPE_DIR/env.sh"
ensure_env interaction 8000

"$PYTHON_BIN" -u "$SCOPE_DIR/live_teach.py" "$@"
