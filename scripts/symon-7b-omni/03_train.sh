#!/usr/bin/env bash
# scripts/symon-7b-omni/03_train.sh — Run training / QLoRA / GRPO workflow from terminal
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_train "symon-7b-omni" "$@"
