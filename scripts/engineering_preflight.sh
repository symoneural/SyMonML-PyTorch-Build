#!/usr/bin/env bash
set -euo pipefail
STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
    PY="${SYMON_PYTHON}"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
elif [[ -x "/home/google/SymonStack/.venv/bin/python" ]]; then
    PY="/home/google/SymonStack/.venv/bin/python"
else
    PY="$(command -v python3)"
fi
exec "${PY}" "${STACK_ROOT}/scripts/engineering_preflight.py" "$@"
