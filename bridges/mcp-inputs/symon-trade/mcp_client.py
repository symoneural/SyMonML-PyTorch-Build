#!/usr/bin/env python3
"""Thin MCP client to exercise the symon-trade server over stdio.

Usage:
    python mcp_client.py                      # connect, list tools
    python mcp_client.py <tool> '<json-args>' # call one tool
    python mcp_client.py get_exchange_status
    python mcp_client.py symon_trade_get_markets '{"params": {"limit": 5}}'

It spawns ``python -m symon_trade.server`` as a subprocess and speaks MCP to it,
inheriting the current environment (so your .env / exported creds apply). This is
the "client side" smoke-test harness; Symon Studio connects to the same server.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def _run(tool: str | None, args: dict) -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "symon_trade.server"],
        env=dict(os.environ),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if tool is None:
                resp = await session.list_tools()
                print(f"{len(resp.tools)} tools:\n")
                for t in resp.tools:
                    ro = (t.annotations.read_only_hint if t.annotations else None)
                    flag = "ro" if ro else "WRITE"
                    print(f"  [{flag:5}] {t.name}")
                return 0
            result = await session.call_tool(tool, arguments=args)
            for block in result.content:
                print(getattr(block, "text", block))
            return 1 if result.is_error else 0


def main() -> None:
    tool = sys.argv[1] if len(sys.argv) > 1 else None
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    sys.exit(asyncio.run(_run(tool, args)))


if __name__ == "__main__":
    main()
