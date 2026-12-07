#!/usr/bin/env bash
# Launches bridges/symon-mcp HTTP/SSE server on the port in bridges/symon-mcp/PORT (9300).
set -euo pipefail
MCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="$(tr -d '[:space:]' < "${MCP_DIR}/PORT")"
echo "Starting SyMoNeuRaL MCP HTTP/SSE bridge on http://${MCP_HOST:-127.0.0.1}:${PORT}/mcp"
exec python3 -u "${MCP_DIR}/http_server.py"
