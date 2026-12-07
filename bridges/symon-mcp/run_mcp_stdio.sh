#!/usr/bin/env bash
# Launches bridges/symon-mcp over silent stdin/stdout (MCP stdio transport).
set -euo pipefail
MCP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -u "${MCP_DIR}/stdio_server.py"
