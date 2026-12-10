#!/usr/bin/env bash
# scripts/symon-322m-instruct/02_prepare_data.sh — Create isolated workspace directories and verify source corpus
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"
symon_model_prepare_data "symon-322m-instruct"
