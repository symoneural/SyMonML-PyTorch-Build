#!/usr/bin/env bash
# Step 2C: TinyStories 322.1M Extended Run (Resume to 2,000 steps = 262M BPE tokens, ~2.4 hours)
# Effective batch: micro=8 x accum=16 x ctx=1024 = 131,072 BPE tok/step

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

systemd-inhibit --what=sleep bash -c '
  set -euo pipefail
  source .venv/bin/activate
  python -u step2/train.py \
    --resume \
    --data-dir step2/data/tinystories \
    --checkpoint-dir step2/checkpoints/tinystories_322m \
    --log-dir step2/runs/tinystories_322m \
    --max-steps 2000 \
    --eval-every 100 \
    --save-every 250 \
    "$@"
' _ "$@"
