#!/usr/bin/env bash
# scripts/symon-12b-vision/02_prepare_data.sh — Create isolated workspace directories and verify source corpus
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_prepare_data "symon-12b-vision"
