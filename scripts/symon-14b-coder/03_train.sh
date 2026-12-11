#!/usr/bin/env bash
# scripts/symon-14b-coder/03_train.sh — Dispatch Symon-Coder ladder rungs & engine checks
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${ROOT}/scripts/lib/model_ops.sh"

SUB="${1:-check}"
case "${SUB}" in
    rung)
        shift || true
        exec bash "${ROOT}/scripts/symon-14b-coder/ladder/run_rung.sh" "$@"
        ;;
    check|ladder)
        symon_model_train "symon-14b-coder" check
        for r in symon-coder-a symon-coder-b symon-coder-c symon-coder-d symon-coder-e symon-coder-f symon-14b-coder; do
            bash "${ROOT}/scripts/symon-14b-coder/ladder/run_rung.sh" "${r}" check
        done
        ;;
    *)
        symon_model_train "symon-14b-coder" "${SUB}" "${@:2}"
        ;;
esac
