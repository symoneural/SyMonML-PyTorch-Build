#!/usr/bin/env bash
# Launches bridges/mcp-outputs/symon-mcp over silent stdin/stdout (MCP stdio transport).
set -euo pipefail
MCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${MCP_DIR}/../../.." && pwd)"

if [[ -x "${MCP_DIR}/.venv/bin/python" ]]; then
    PY="${MCP_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
else
    PY="$(command -v python3)"
fi

exec "${PY}" -u "${MCP_DIR}/stdio_server.py"
