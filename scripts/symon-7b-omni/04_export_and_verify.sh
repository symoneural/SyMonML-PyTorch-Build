#!/usr/bin/env bash
# scripts/symon-7b-omni/04_export_and_verify.sh — Export GGUF/HF artifacts and run verification probes
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_export_verify "symon-7b-omni"
