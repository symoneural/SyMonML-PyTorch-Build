#!/usr/bin/env bash
# scripts/symon-7b-omni/01_preflight.sh — Hardware, CUDA, VRAM, disk, and engine preflight check
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_preflight "symon-7b-omni"
