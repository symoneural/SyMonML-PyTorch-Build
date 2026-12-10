#!/usr/bin/env bash
set -euo pipefail
LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${LAB_DIR}/../../../engines/transformer_torch" && pwd)"
cd "$ENGINE_DIR"
source "$ENGINE_DIR/env.sh"
ensure_env bin 14600
mkdir -p "$LAB_DIR/runs" "$LAB_DIR/checkpoints"
if [[ ! -f "$LAB_DIR/data/train.bin" ]]; then
    ensure_env prepare
    "$PYTHON_BIN" "$ENGINE_DIR/prepare_shards.py" --dataset tinystories --out-dir "$LAB_DIR/data" || true
fi
"$PYTHON_BIN" -u "$ENGINE_DIR/train_bin.py" \
  --data-dir "$LAB_DIR/data" \
  --checkpoint-dir "$LAB_DIR/checkpoints" \
  --log-dir "$LAB_DIR/runs" \
  --max-steps 100 --eval-every 25 --save-every 50 "$@"
