#!/usr/bin/env bash
# scripts/symon_mining_rd.sh — Start/Stop/Pause/Resume/Status CLI for Symon Mining R&D Loop
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${STACK_ROOT}/.venv/bin/python"
[[ -x "${PYTHON_BIN}" ]] || PYTHON_BIN="python3"
exec "${PYTHON_BIN}" "${SCRIPT_DIR}/symon_mining_rd.py" "$@"
