#!/usr/bin/env bash
# Step 3B: FineWeb-Edu 322.1M Pretraining — High-VRAM 15.3 GiB Preset (micro_batch=9, grad_accum=14)
# Effective batch: 9 x 14 x 1024 = 129,024 BPE tok/step
# Verified: 14.19 / 14.51 GB PyTorch (15,288 MiB nvidia-smi), ~30,712 BPE tok/s headless
# Best used in headless AMD compute mode (scripts/gpu-display-mode.sh compute).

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
    --micro-batch 9 --grad-accum 14 \
    --max-steps 18000 --warmup-steps 300 --decay-steps 1800 \
    --eval-every 500 --save-every 500 \
    --preview-prompt "The reason the sky looks blue is because" \
    "$@" \
    2>&1 | tee -a step2/fineweb_322m.log
' _ "$@"
