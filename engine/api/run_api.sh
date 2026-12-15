#!/usr/bin/env bash
# Launches engine/api FastAPI server on the exact port declared in engine/api/PORT (9100).
set -euo pipefail

API_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${API_DIR}/../.." && pwd)"
PORT="$(tr -d '[:space:]' < "${API_DIR}/PORT")"
HOST="${API_HOST:-127.0.0.1}"

if [[ -x "${API_DIR}/.venv/bin/python" ]]; then
    PY="${API_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/training/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/training/.venv/bin/python"
else
    PY="$(command -v python3)"
fi

echo "Starting SyMoNeuRaL engine/api on http://${HOST}:${PORT} (python=${PY})"
PYTHONPATH="${STACK_ROOT}${PYTHONPATH:+:${PYTHONPATH}}" exec "${PY}" -m engine.api.app
