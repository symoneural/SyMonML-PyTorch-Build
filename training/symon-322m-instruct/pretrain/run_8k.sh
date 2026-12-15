#!/usr/bin/env bash
set -euo pipefail
PRETRAIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${PRETRAIN_DIR}/../../../engine/training/transformer_torch" && pwd)"
cd "$ENGINE_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env bin 8400
mkdir -p "$PRETRAIN_DIR/runs" "$PRETRAIN_DIR/checkpoints"
if [[ ! -f "$PRETRAIN_DIR/data/train.bin" ]]; then
    ensure_env prepare
    "$PYTHON_BIN" "$ENGINE_DIR/prepare_shards.py" --dataset fineweb-edu --out-dir "$PRETRAIN_DIR/data" --max-tokens 2500000000 --val-tokens 5000000 || true
fi
run_with_sleep_inhibit "$PYTHON_BIN" -u "$ENGINE_DIR/train_bin.py" \
  --resume \
  --data-dir "$PRETRAIN_DIR/data" \
  --checkpoint-dir "$PRETRAIN_DIR/checkpoints" \
  --log-dir "$PRETRAIN_DIR/runs" \
  --micro-batch 16 --grad-accum 8 --grad-ckpt \
  --max-steps 18000 --warmup-steps 300 --decay-steps 1800 \
  --eval-every 500 --save-every 500 \
  --preview-prompt "The reason the sky looks blue is because" \
  "$@" 2>&1 | tee -a "$PRETRAIN_DIR/runs/fineweb_322m.log"
