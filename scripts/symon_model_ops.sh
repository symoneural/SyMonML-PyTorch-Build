#!/usr/bin/env bash
# scripts/symon_model_ops.sh — Unified Parameterized Model Ops Entrypoint
#
# Replaces 100 per-model scripts/symon-*/01..05_*.sh wrappers cleanly under a
# single functional CLI entrypoint backed by scripts/lib/model_ops.sh and
# training/<model_id>/recipe.json.
#
# Usage:
#   bash scripts/symon_model_ops.sh <model_id> <step> [args...]
#
# Steps:
#   preflight    (alias: 01_preflight)
#   prepare      (aliases: prepare_data, 02_prepare_data)
#   train        (alias: 03_train; args default to check/smoke/run)
#   export       (aliases: export_and_verify, 04_export_and_verify)
#   commission   (alias: 05_commission)
#   rung         (symon-14b-coder only: forward to scripts/training/symon-14b-coder-ladder/run_rung.sh)
set -euo pipefail

if [[ $# -lt 2 ]]; then
    echo "Usage: bash scripts/symon_model_ops.sh <model_id> <preflight|prepare|train|export|commission|rung> [args...]" >&2
    exit 2
fi

MODEL_ID="$1"
STEP="$2"
shift 2

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"

case "${STEP}" in
    preflight|01_preflight|01_preflight.sh)
        symon_model_preflight "${MODEL_ID}"
        ;;
    prepare|prepare_data|02_prepare_data|02_prepare_data.sh)
        symon_model_prepare_data "${MODEL_ID}"
        ;;
    train|03_train|03_train.sh)
        if [[ "${MODEL_ID}" == "symon-14b-coder" ]]; then
            sub="${1:-check}"
            case "${sub}" in
                rung)
                    shift || true
                    exec bash "${ROOT}/scripts/training/symon-14b-coder-ladder/run_rung.sh" "$@"
                    ;;
                check|ladder)
                    symon_model_train "symon-14b-coder" check
                    for r in symon-coder-a symon-coder-b symon-coder-c symon-coder-d symon-coder-e symon-coder-f symon-14b-coder; do
                        bash "${ROOT}/scripts/training/symon-14b-coder-ladder/run_rung.sh" "${r}" check
                    done
                    ;;
                *)
                    symon_model_train "symon-14b-coder" "${sub}" "${@:2}"
                    ;;
            esac
        else
            symon_model_train "${MODEL_ID}" "$@"
        fi
        ;;
    rung)
        if [[ "${MODEL_ID}" != "symon-14b-coder" ]]; then
            echo "ERROR: 'rung' step is only supported for symon-14b-coder (got ${MODEL_ID})" >&2
            exit 2
        fi
        exec bash "${ROOT}/scripts/training/symon-14b-coder-ladder/run_rung.sh" "$@"
        ;;
    export|export_and_verify|04_export_and_verify|04_export_and_verify.sh)
        symon_model_export_verify "${MODEL_ID}"
        ;;
    commission|05_commission|05_commission.sh)
        symon_model_commission "${MODEL_ID}"
        ;;
    *)
        echo "ERROR: Unknown step '${STEP}' (expected preflight|prepare|train|export|commission|rung)" >&2
        exit 2
        ;;
esac
