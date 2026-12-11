#!/usr/bin/env bash
# scripts/symon-322m-instruct/03_train.sh — Run 100% first-party Symon training / GRPO / adapter workflow from terminal
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_train "symon-322m-instruct" "$@"
