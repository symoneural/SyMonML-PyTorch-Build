#!/usr/bin/env bash
# scripts/symon-describe/05_commission.sh — Run commissioning checks and print Admin activation instructions
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_commission "symon-describe"
