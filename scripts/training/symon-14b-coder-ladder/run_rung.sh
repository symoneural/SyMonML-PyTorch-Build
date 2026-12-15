#!/usr/bin/env bash
# scripts/training/symon-14b-coder-ladder/run_rung.sh — Execute any Symon-Coder ladder rung cleanly
# Usage:
#   bash scripts/training/symon-14b-coder-ladder/run_rung.sh <rung_id> [check|prepare|train|fim-rl|eval|export] [extra args...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
    PY_BIN="${SYMON_PYTHON}"
elif [[ -x "${ROOT}/.venv/bin/python" ]]; then
    PY_BIN="${ROOT}/.venv/bin/python"
elif [[ -x "/home/google/SymonStack/.venv/bin/python" ]]; then
    PY_BIN="/home/google/SymonStack/.venv/bin/python"
else
    PY_BIN="$(command -v python3)"
fi
RUNNER="${ROOT}/training/symon-14b-coder/run_coder_rung.py"

RUNG_ID="${1:-symon-coder-b}"
MODE="${2:-check}"
if [[ $# -ge 2 ]]; then
    shift 2
elif [[ $# -ge 1 ]]; then
    shift 1
fi

RUN_DIR="${ROOT}/training/symon-14b-coder/rungs/${RUNG_ID}/runs"
mkdir -p "${RUN_DIR}"
RUN_LOG="${RUN_DIR}/train.log"

if [[ "${RUNG_ID}" == "symon-coder-a" && ( "${MODE}" == "train" || "${MODE}" == "run" ) ]]; then
    exec bash "${ROOT}/training/symon-322m-instruct/sft/run_coder_sft.sh" run \
        --checkpoint-dir "${ROOT}/training/symon-322m-instruct/sft/runs/symon-322m-coder-6500/checkpoints" \
        --max-steps 6500 --resume "$@"
fi

[[ "${MODE}" == "run" ]] && MODE="train"

if [[ "${SYMON_NO_TEE:-0}" == "1" ]]; then
    exec "${PY_BIN}" -u "${RUNNER}" --rung "${RUNG_ID}" --mode "${MODE}" "$@"
else
    exec "${PY_BIN}" -u "${RUNNER}" --rung "${RUNG_ID}" --mode "${MODE}" "$@" 2>&1 | tee -a "${RUN_LOG}"
fi
