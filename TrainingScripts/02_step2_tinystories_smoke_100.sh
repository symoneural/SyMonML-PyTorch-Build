#!/usr/bin/env bash
# Step 2C: TinyStories 322.1M 100-Step Smoke Test (13.1M BPE tokens, ~7 minutes)
# Verified: 13.33 / 13.66 GB PyTorch (14,422 MiB nvidia-smi), ~30,565 BPE tok/s, val_loss 10.995 -> 4.1787

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

source .venv/bin/activate
python -u step2/train.py \
  --data-dir step2/data/tinystories \
  --checkpoint-dir step2/checkpoints/tinystories_322m \
  --log-dir step2/runs/tinystories_322m \
  --max-steps 100 \
  --eval-every 25 \
  --save-every 50 \
  "$@"
