#!/usr/bin/env bash
# scripts/symon-generate/04_export_and_verify.sh — Run held-out verification and export BF16 safetensors + shared core
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_export_verify "symon-generate"
