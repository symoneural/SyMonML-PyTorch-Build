#!/usr/bin/env bash
# Serves the 100% decoupled portal/ static + subpath proxy server on portal/PORT (8000).
# Supports both http://127.0.0.1:8000/ and https://symoneural.com/symontraining/
set -euo pipefail
PORTAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PORTAL_PORT="$(tr -d '[:space:]' < "${PORTAL_DIR}/PORT")"
export PORTAL_HOST="${PORTAL_HOST:-127.0.0.1}"
exec python3 -u "${PORTAL_DIR}/server.py"
