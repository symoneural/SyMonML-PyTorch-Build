#!/usr/bin/env bash
# Serves the decoupled portal/ web app + subpath reverse proxy on portal/PORT (8000).
# Prefers the React + Flask + Waitress server when portal/web/dist and Flask are present;
# falls back cleanly to the zero-dependency stdlib portal/server.py (or when PORTAL_LEGACY=1).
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

if [[ "${PORTAL_LEGACY:-0}" != "1" ]] \
   && [[ -f "${PORTAL_DIR}/web/dist/index.html" ]] \
   && "${PY}" -c "import flask, waitress" >/dev/null 2>&1; then
    exec "${PY}" -u "${PORTAL_DIR}/flask_app.py"
fi

exec "${PY}" -u "${PORTAL_DIR}/server.py"
