#!/usr/bin/env bash
# scripts/symon_mining_rd.sh — Start/Stop/Pause/Resume/Status CLI for Symon Mining R&D Loop
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
    PYTHON_BIN="${SYMON_PYTHON}"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PYTHON_BIN="${STACK_ROOT}/.venv/bin/python"
elif [[ -x "/home/google/SymonStack/.venv/bin/python" ]]; then
    PYTHON_BIN="/home/google/SymonStack/.venv/bin/python"
else
    PYTHON_BIN="$(command -v python3)"
fi
exec "${PYTHON_BIN}" "${SCRIPT_DIR}/symon_mining_rd.py" "$@"
