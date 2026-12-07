#!/usr/bin/env bash
set -euo pipefail
SCOPE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$SCOPE_DIR"
source "$SCOPE_DIR/env.sh"
ensure_env bin 8400
mkdir -p "$SCOPE_DIR/fineweb_322m/runs" "$SCOPE_DIR/fineweb_322m/checkpoints"
if [[ ! -f "$SCOPE_DIR/fineweb_322m/data/train.bin" ]]; then
    ensure_env prepare
    "$PYTHON_BIN" "$SCOPE_DIR/prepare_shards.py" --dataset fineweb-edu --out-dir "$SCOPE_DIR/fineweb_322m/data" --max-tokens 2500000000 --val-tokens 5000000 || true
fi
run_with_sleep_inhibit "$PYTHON_BIN" -u "$SCOPE_DIR/train_bin.py" \
  --resume \
  --data-dir "$SCOPE_DIR/fineweb_322m/data" \
  --checkpoint-dir "$SCOPE_DIR/fineweb_322m/checkpoints" \
  --log-dir "$SCOPE_DIR/fineweb_322m/runs" \
  --micro-batch 16 --grad-accum 8 --grad-ckpt \
  --max-steps 18000 --warmup-steps 300 --decay-steps 1800 \
  --eval-every 500 --save-every 500 \
  --preview-prompt "The reason the sky looks blue is because" \
  "$@" 2>&1 | tee -a "$SCOPE_DIR/fineweb_322m/runs/fineweb_322m.log"
