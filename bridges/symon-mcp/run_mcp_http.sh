#!/usr/bin/env bash
# Launches bridges/symon-mcp HTTP/SSE server on the port in bridges/symon-mcp/PORT (9300).
set -euo pipefail
MCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${MCP_DIR}/../.." && pwd)"
PORT="$(tr -d '[:space:]' < "${MCP_DIR}/PORT")"

if [[ -x "${MCP_DIR}/.venv/bin/python" ]]; then
    PY="${MCP_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
else
    PY="$(command -v python3)"
fi

echo "Starting SyMoNeuRaL MCP HTTP/SSE bridge on http://${MCP_HOST:-127.0.0.1}:${PORT}/mcp (python=${PY})"
exec "${PY}" -u "${MCP_DIR}/http_server.py"
