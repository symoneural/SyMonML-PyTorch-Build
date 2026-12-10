#!/usr/bin/env bash
# Launches the React + Flask + Waitress portal on portal/PORT (8000).
set -euo pipefail

PORTAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${PORTAL_DIR}/.." && pwd)"
export PORTAL_PORT="$(tr -d '[:space:]' < "${PORTAL_DIR}/PORT")"
export PORTAL_HOST="${PORTAL_HOST:-127.0.0.1}"
export PORTAL_API_UPSTREAM="${PORTAL_API_UPSTREAM:-http://127.0.0.1:9100}"
export PORTAL_MCP_UPSTREAM="${PORTAL_MCP_UPSTREAM:-http://127.0.0.1:9300}"

if [[ -x "${PORTAL_DIR}/.venv/bin/python" ]]; then
    PY="${PORTAL_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
else
    PY="$(command -v python3)"
fi

if [[ ! -f "${PORTAL_DIR}/web/dist/index.html" ]]; then
    echo "FATAL: ${PORTAL_DIR}/web/dist/index.html is missing — run 'make build-web' first." >&2
    exit 1
fi
if ! "${PY}" -c "import flask, waitress" >/dev/null 2>&1; then
    echo "FATAL: flask and waitress must be installed in ${PY} — run 'make install-deps' first." >&2
    exit 1
fi

exec "${PY}" -u "${PORTAL_DIR}/flask_app.py"
