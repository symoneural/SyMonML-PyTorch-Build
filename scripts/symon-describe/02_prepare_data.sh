#!/usr/bin/env bash
# scripts/symon-describe/02_prepare_data.sh — Create isolated visual directories and stage provenance manifest
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_prepare_data "symon-describe"
