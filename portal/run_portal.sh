#!/usr/bin/env bash
# Serves the decoupled portal/ web app + subpath reverse proxy on portal/PORT (8000).
# Prefers the React + Flask + Waitress server when portal/web/dist and Flask are present;
# falls back cleanly to the zero-dependency stdlib portal/server.py (or when PORTAL_LEGACY=1).
set -euo pipefail
PORTAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PORTAL_PORT="$(tr -d '[:space:]' < "${PORTAL_DIR}/PORT")"
export PORTAL_HOST="${PORTAL_HOST:-127.0.0.1}"
export PORTAL_API_UPSTREAM="${PORTAL_API_UPSTREAM:-http://127.0.0.1:9100}"
export PORTAL_MCP_UPSTREAM="${PORTAL_MCP_UPSTREAM:-http://127.0.0.1:9300}"

if [[ "${PORTAL_LEGACY:-0}" != "1" ]] \
   && [[ -f "${PORTAL_DIR}/web/dist/index.html" ]] \
   && python3 -c "import flask, waitress" >/dev/null 2>&1; then
    exec python3 -u "${PORTAL_DIR}/flask_app.py"
fi

exec python3 -u "${PORTAL_DIR}/server.py"
