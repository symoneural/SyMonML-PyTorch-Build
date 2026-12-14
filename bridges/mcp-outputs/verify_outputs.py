#!/usr/bin/env python3
"""Verify bridges/mcp-outputs server manifest and underlying symon-mcp registry."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SYMON_MCP_DIR = ROOT / "symon-mcp"


def main() -> None:
    cfg = json.loads((ROOT / "servers.json").read_text(encoding="utf-8"))
    assert cfg.get("role") == "mcp_output_server"
    servers = cfg.get("servers") or []
    assert any(s.get("id") == "symon-mcp" and s.get("port") == 9300 for s in servers)

    sys.path.insert(0, str(SYMON_MCP_DIR))
    from tools import SERVER_INFO, TOOL_DEFINITIONS  # noqa: E402

    assert SERVER_INFO["name"] == "symon-mcp"
    tool_names = {t["name"] for t in TOOL_DEFINITIONS}
    assert {"generate", "chat", "list_minio_artifacts", "gpu_telemetry"}.issubset(tool_names)

    swarms_dir = ROOT / "swarms-mcp"
    assert any(s.get("id") == "swarms-mcp" for s in servers)
    sys.path.insert(0, str(swarms_dir))
    import server as swarms_server  # noqa: E402

    swarms_tools = {t["name"] for t in swarms_server.TOOL_DEFINITIONS}
    assert swarms_tools == {"run_swarms_agent", "get_swarms_run"}
    print(
        f"OK: verified MCP output servers '{SERVER_INFO['name']}' ({len(tool_names)} tools) "
        f"and '{swarms_server.SERVER_INFO['name']}' ({len(swarms_tools)} tools)"
    )


if __name__ == "__main__":
    main()
