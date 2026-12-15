"""Pure JSON-RPC 2.0 stdio client for local MCP servers delegating to `shared.ipc.stdio_proxy`."""
from __future__ import annotations

from pathlib import Path

from shared.ipc.stdio_proxy import StdioMcpProxyClient
from shared.ipc.transport_state import MCP_STDIO_SCRIPT, STACK_ROOT

SYMON_MCP_STDIO = MCP_STDIO_SCRIPT


class StdioMcpClient(StdioMcpProxyClient):
    """Engine-side MCP stdio client backed by the single hardened `StdioMcpProxyClient`."""

    def __init__(self, script_path: Path | None = None, python_exe: str | None = None) -> None:
        super().__init__(script_path=Path(script_path or SYMON_MCP_STDIO), python_exe=python_exe)


_MCP_CLIENT = StdioMcpClient()


def get_symon_mcp_stdio() -> StdioMcpClient:
    return _MCP_CLIENT


__all__ = ["STACK_ROOT", "SYMON_MCP_STDIO", "StdioMcpClient", "get_symon_mcp_stdio"]
