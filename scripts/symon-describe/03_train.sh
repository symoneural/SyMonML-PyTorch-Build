#!/usr/bin/env bash
# scripts/symon-describe/03_train.sh — Run training / core transfer from terminal (monitoring stays in WebUI)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_train "symon-describe" "$@"
