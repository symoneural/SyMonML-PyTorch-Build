#!/usr/bin/env bash
# Step 3B: FineWeb-Edu 322.1M Pretraining — Standard 14.4 GiB Preset (micro_batch=8, grad_accum=16)
# Effective batch: 8 x 16 x 1024 = 131,072 BPE tok/step (~2.36B tokens at 18,000 steps)
# Verified: 13.33 / 13.66 GB PyTorch (14,422 MiB nvidia-smi), ~30,500 BPE tok/s headless
# Safe to run fresh or resume: --resume auto-starts fresh if latest.pt does not exist yet.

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
    --micro-batch 8 --grad-accum 16 \
    --max-steps 18000 --warmup-steps 300 --decay-steps 1800 \
    --eval-every 500 --save-every 500 \
    --preview-prompt "The reason the sky looks blue is because" \
    "$@" \
    2>&1 | tee -a step2/fineweb_322m.log
' _ "$@"
