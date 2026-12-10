#!/usr/bin/env python3
"""
bridges/mcp-outputs/symon-mcp/stdio_server.py — Silent JSON-RPC 2.0 MCP Output Server over stdin/stdout.
Zero banners on stdout (all diagnostics go to stderr). Ready for Claude Desktop,
CLI agents, or any standard MCP stdio client.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_MCP_DIR = str(Path(__file__).resolve().parent)
if _MCP_DIR not in sys.path:
    sys.path.insert(0, _MCP_DIR)

from tools import handle_jsonrpc


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_jsonrpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
