#!/usr/bin/env bash
# Step 3B: FineWeb-Edu 322.1M Pretraining — Mid-VRAM ~9.8 GiB Preset (micro_batch=4, grad_accum=32)
# Effective batch: 4 x 32 x 1024 = 131,072 BPE tok/step (mathematically identical to mb=8 x accum=16)
# Verified: ~9.03 GB PyTorch (~9.8 GiB nvidia-smi), ~27,700 BPE tok/s — great with dual monitors on.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

systemd-inhibit --what=sleep bash -c '
  set -euo pipefail
  source .venv/bin/activate
  python -u step2/train.py \
    --resume \
    --data-dir step2/data/fineweb-edu \
    --checkpoint-dir step2/checkpoints/fineweb_322m \
    --log-dir step2/runs/fineweb_322m \
    --micro-batch 4 --grad-accum 32 \
    --max-steps 18000 --warmup-steps 300 --decay-steps 1800 \
    --eval-every 500 --save-every 500 \
    --preview-prompt "The reason the sky looks blue is because" \
    "$@" \
    2>&1 | tee -a step2/fineweb_322m.log
' _ "$@"
