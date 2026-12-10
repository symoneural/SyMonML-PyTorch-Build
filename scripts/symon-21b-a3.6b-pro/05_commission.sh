#!/usr/bin/env bash
# scripts/symon-21b-a3.6b-pro/05_commission.sh — Run commissioning checks and print Admin activation steps
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_commission "symon-21b-a3.6b-pro"
