#!/usr/bin/env bash
# Step 2B: 3-Step VRAM & Throughput Preflight Benchmark (322.1M Modern Transformer)
# Usage:
#   bash TrainingScripts/00_step2_vram_preflight.sh        # defaults to micro_batch=9
#   bash TrainingScripts/00_step2_vram_preflight.sh 8      # test micro_batch=8
#   bash TrainingScripts/00_step2_vram_preflight.sh 10     # test micro_batch=10

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

MICRO_BATCH="${1:-9}"
shift || true

source .venv/bin/activate
python -u step2/model.py \
  --micro-batch "$MICRO_BATCH" \
  --no-ckpt \
  --compile \
  "$@"
