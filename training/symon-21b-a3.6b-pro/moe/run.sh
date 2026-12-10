#!/usr/bin/env bash
# Sparse Mixture-of-Experts — Live Engine Runner for symon-21b-a3.6b-pro
set -euo pipefail
MOE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${MOE_DIR}/../../.." && pwd)"
exec bash "${STACK_ROOT}/scripts/symon-21b-a3.6b-pro/03_train.sh" "${1:-smoke}"
