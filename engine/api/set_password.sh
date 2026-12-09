#!/usr/bin/env bash
# First-time password & one-time invite helper for SyMoNeuRaL /administration
set -euo pipefail
API_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${API_DIR}/../.." && pwd)"

if [[ -x "${API_DIR}/.venv/bin/python" ]]; then
    PY="${API_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
else
    PY="$(command -v python3)"
fi

exec "${PY}" "${API_DIR}/set_password.py" "$@"
