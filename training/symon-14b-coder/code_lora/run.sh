#!/usr/bin/env bash
# Code & Fill-in-the-Middle LoRA — Live Engine Runner for symon-14b-coder
set -euo pipefail
CODE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${CODE_DIR}/../../.." && pwd)"
exec bash "${STACK_ROOT}/scripts/symon-14b-coder/03_train.sh" "${1:-smoke}"
