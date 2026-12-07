#!/usr/bin/env bash
set -euo pipefail
SCOPE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$SCOPE_DIR"
source "$SCOPE_DIR/env.sh"
ensure_env bin 14600
mkdir -p "$SCOPE_DIR/tinystories_322m/runs" "$SCOPE_DIR/tinystories_322m/checkpoints"
if [[ ! -f "$SCOPE_DIR/tinystories_322m/data/train.bin" ]]; then
    ensure_env prepare
    "$PYTHON_BIN" "$SCOPE_DIR/prepare_shards.py" --dataset tinystories --out-dir "$SCOPE_DIR/tinystories_322m/data" || true
fi
run_with_sleep_inhibit "$PYTHON_BIN" -u "$SCOPE_DIR/train_bin.py" \
  --resume \
  --data-dir "$SCOPE_DIR/tinystories_322m/data" \
  --checkpoint-dir "$SCOPE_DIR/tinystories_322m/checkpoints" \
  --log-dir "$SCOPE_DIR/tinystories_322m/runs" \
  --max-steps 2000 --eval-every 100 --save-every 250 "$@"
