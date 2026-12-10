#!/usr/bin/env bash
# Long-Context Mid-Training (1k -> 4k RoPE) off 100% first-party FineWeb-Edu 322M base.
# Usage:
#   bash run.sh check   # Verify base checkpoint + data shards + provenance without training
#   bash run.sh smoke   # 8-step ctx=4096 GPU VRAM/step verification in isolated runs/smoke
#   bash run.sh run     # Full 2,000-step 1k -> 4k extension (auto-resumes if latest.pt exists)
set -euo pipefail

LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODEL_DIR="$(cd "${LAB_DIR}/../.." && pwd)"
ENGINE_DIR="$(cd "${MODEL_DIR}/../engines/transformer_torch" && pwd)"
source "${ENGINE_DIR}/env.sh"

MODE="${1:-run}"
shift || true

BASE_CKPT="${MODEL_DIR}/pretrain/checkpoints/best.pt"
DATA_DIR="${MODEL_DIR}/pretrain/data"

ensure_env bin

if [[ ! -f "${BASE_CKPT}" ]]; then
    echo "ERROR: First-party base checkpoint missing: ${BASE_CKPT}" >&2
    exit 1
fi
if [[ ! -f "${DATA_DIR}/train.bin" || ! -f "${DATA_DIR}/val.bin" ]]; then
    echo "ERROR: FineWeb-Edu binary shards missing in ${DATA_DIR}" >&2
    exit 1
fi

write_prov() {
    local target_dir="$1"
    PYTHONPATH="${ENGINE_DIR}" "${PYTHON_BIN}" - "$target_dir" "$BASE_CKPT" <<'PY'
import sys
from pathlib import Path
from provenance import enforce_first_party_provenance, write_provenance_artifacts

ckpt_dir = Path(sys.argv[1])
init_from = Path(sys.argv[2])
receipt = enforce_first_party_provenance(
    stage="long_context_4k",
    model_name="Symon-322M-LongContext-4K",
    datasets=["fineweb-edu"],
    init_from=init_from,
)
write_provenance_artifacts(ckpt_dir, receipt)
print(f"[provenance] {receipt['model_name']} cleared -> {ckpt_dir / 'provenance.json'}")
PY
}

if [[ "$MODE" == "check" ]]; then
    echo "========================================================================"
    echo "symon-322m-instruct/labs/long_context · 1k -> 4k RoPE Preflight"
    echo "Base CKPT : ${BASE_CKPT}"
    echo "Data Dir  : ${DATA_DIR}"
    echo "========================================================================"
    PYTHONPATH="${ENGINE_DIR}" "${PYTHON_BIN}" - "$BASE_CKPT" <<'PY'
import sys, torch
from provenance import enforce_first_party_provenance
ckpt = torch.load(sys.argv[1], map_location="cpu", weights_only=False)
mcfg = ckpt.get("model_config") or {}
enforce_first_party_provenance(stage="long_context_4k", model_name="Symon-322M-LongContext-4K", datasets=["fineweb-edu"])
print(f"Base step={ckpt.get('step')} | ctx={mcfg.get('context_len')} | vocab={mcfg.get('vocab_size')} | provenance=CLEARED")
PY
    exit 0
fi

if [[ "$MODE" == "smoke" ]]; then
    RUN_DIR="${LAB_DIR}/runs/smoke"
    mkdir -p "${RUN_DIR}/checkpoints" "${RUN_DIR}/tb"
    write_prov "${RUN_DIR}/checkpoints"
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${ENGINE_DIR}/train_bin.py" \
        --init-from "${BASE_CKPT}" \
        --data-dir "${DATA_DIR}" \
        --checkpoint-dir "${RUN_DIR}/checkpoints" \
        --log-dir "${RUN_DIR}/tb" \
        --context-len 4096 \
        --rope-theta 100000 \
        --grad-ckpt \
        --micro-batch "${SYMON_LONG_CTX_MB:-1}" \
        --grad-accum 4 \
        --max-steps 8 \
        --warmup-steps 2 \
        --decay-steps 2 \
        --eval-every 4 \
        --save-every 4 \
        --max-lr 1e-4 \
        --min-lr 2e-5 \
        --max-vram-gb 14.8 \
        "$@" 2>&1 | tee -a "${RUN_DIR}/training.log"
    exit 0
fi

if [[ "$MODE" == "run" ]]; then
    CKPT_DIR="${LAB_DIR}/checkpoints"
    RUN_DIR="${LAB_DIR}/runs"
    mkdir -p "${CKPT_DIR}" "${RUN_DIR}"
    write_prov "${CKPT_DIR}"
    RESUME_FLAG=(--init-from "${BASE_CKPT}")
    if [[ -f "${CKPT_DIR}/latest.pt" ]]; then
        RESUME_FLAG=(--resume)
    fi
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${ENGINE_DIR}/train_bin.py" \
        "${RESUME_FLAG[@]}" \
        --data-dir "${DATA_DIR}" \
        --checkpoint-dir "${CKPT_DIR}" \
        --log-dir "${RUN_DIR}" \
        --context-len 4096 \
        --rope-theta 100000 \
        --grad-ckpt \
        --micro-batch "${SYMON_LONG_CTX_MB:-2}" \
        --grad-accum "${SYMON_LONG_CTX_GA:-8}" \
        --max-steps 2000 \
        --warmup-steps 100 \
        --decay-steps 400 \
        --eval-every 200 \
        --save-every 200 \
        --max-lr 1e-4 \
        --min-lr 2e-5 \
        --max-vram-gb 14.8 \
        "$@" 2>&1 | tee -a "${RUN_DIR}/long_context_4k.log"
    exit 0
fi

echo "Usage: $0 [check|smoke|run] [extra train_bin.py args]" >&2
exit 2
