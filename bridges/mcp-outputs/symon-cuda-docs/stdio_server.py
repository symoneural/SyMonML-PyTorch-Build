#!/usr/bin/env python3
"""Silent JSON-RPC 2.0 MCP stdio server for Symon CUDA 13.5 & NVIDIA Reference Docs.

Zero diagnostic output is ever written to stdout; all operational logs go to stderr.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_MCP_DIR = str(Path(__file__).resolve().parent)
if _MCP_DIR not in sys.path:
    sys.path.insert(0, _MCP_DIR)

from config import load_config  # noqa: E402
from tools import handle_jsonrpc  # noqa: E402


def main() -> None:
    cfg = load_config()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_jsonrpc(req, cfg=cfg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
