#!/usr/bin/env bash
# First-Party Commercial Direct Preference Optimization (DPO) Launcher
# Uses HelpSteer2 (CC-BY-4.0) + oasst2 (Apache-2.0) + local interactions.
# Usage:
#   bash run.sh check   # Verify reference SFT checkpoint & provenance gate
#   bash run.sh smoke   # 8-step GPU DPO check in isolated runs/smoke
#   bash run.sh run     # Full 600-step commercial DPO alignment (auto-resumes latest.pt)
set -euo pipefail

DPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODEL_DIR="$(cd "${DPO_DIR}/../.." && pwd)"
ENGINE_DIR="$(cd "${MODEL_DIR}/../../engine/training/transformer_torch" && pwd)"
source "${ENGINE_DIR}/env.sh"
ensure_env prepare

MODE="${1:-run}"
shift || true

CODER_BEST="${MODEL_DIR}/sft/runs/symon-322m-coder/checkpoints/best.pt"
CHAT_BEST="${MODEL_DIR}/sft/checkpoints/best.pt"
PRETRAIN_BEST="${MODEL_DIR}/pretrain/checkpoints/best.pt"
INIT_CKPT="$PRETRAIN_BEST"
if [[ -f "$CODER_BEST" ]]; then
    INIT_CKPT="$CODER_BEST"
elif [[ -f "$CHAT_BEST" ]]; then
    INIT_CKPT="$CHAT_BEST"
fi
if [[ -n "${SYMON_DPO_INIT:-}" ]]; then
    INIT_CKPT="${SYMON_DPO_INIT}"
fi

if [[ "$MODE" == "check" ]]; then
    echo "========================================================================"
    echo "symon-322m-instruct/align/dpo · Commercial Preference Alignment Preflight"
    echo "Init CKPT : ${INIT_CKPT}"
    echo "========================================================================"
    PYTHONPATH="${ENGINE_DIR}" "${PYTHON_BIN}" - "$INIT_CKPT" <<'PY'
import sys
from pathlib import Path
from provenance import enforce_first_party_provenance
init_p = Path(sys.argv[1])
enforce_first_party_provenance(stage="dpo_322m", model_name="Symon-322M-DPO", datasets=["helpsteer2", "oasst2"], init_from=init_p)
print(f"Init exists={init_p.is_file()} ({init_p}) | provenance=CLEARED")
PY
    exit 0
fi

if [[ "$MODE" == "smoke" ]]; then
    RUN_DIR="${DPO_DIR}/runs/smoke"
    mkdir -p "${RUN_DIR}/checkpoints"
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${DPO_DIR}/train_dpo.py" \
        --init-from "${INIT_CKPT}" \
        --checkpoint-dir "${RUN_DIR}/checkpoints" \
        --cache-path "${RUN_DIR}/dpo_smoke_cache.pt" \
        --datasets "helpsteer2" \
        --model-name "Symon-322M-DPO-Smoke" \
        --max-examples 120 \
        --max-seq-len 512 \
        --max-steps 8 \
        --micro-batch 2 \
        --grad-accum 2 \
        --eval-every 4 \
        --save-every 4 \
        --grad-ckpt \
        "$@" 2>&1 | tee -a "${RUN_DIR}/training.log"
    exit 0
fi

if [[ "$MODE" == "run" ]]; then
    CKPT_DIR="${SYMON_DPO_CKPT_DIR:-${DPO_DIR}/checkpoints}"
    RUN_DIR="${SYMON_DPO_RUN_DIR:-${DPO_DIR}/runs}"
    mkdir -p "${CKPT_DIR}" "${RUN_DIR}"
    RESUME_FLAG=()
    if [[ -f "${CKPT_DIR}/latest.pt" ]]; then
        RESUME_FLAG=(--resume)
    fi
    run_with_sleep_inhibit "${PYTHON_BIN}" -u "${DPO_DIR}/train_dpo.py" \
        --init-from "${INIT_CKPT}" \
        --checkpoint-dir "${CKPT_DIR}" \
        --cache-path "${DPO_DIR}/data/dpo_commercial_cache.pt" \
        --datasets "helpsteer2,oasst2" \
        --model-name "Symon-322M-DPO" \
        --max-examples 12000 \
        --max-seq-len 1024 \
        --max-steps 600 \
        --micro-batch 2 \
        --grad-accum 8 \
        --eval-every 50 \
        --save-every 100 \
        --grad-ckpt \
        "${RESUME_FLAG[@]}" \
        "$@" 2>&1 | tee -a "${RUN_DIR}/dpo_322m.log"
    exit 0
fi

echo "Usage: $0 [check|smoke|run] [extra train_dpo.py args]" >&2
exit 2
