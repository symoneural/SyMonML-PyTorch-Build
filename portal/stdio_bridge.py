"""Backwards-compatible IPC shim delegating to `shared.ipc`.

# TEMP-SCAFFOLD(owner=shared-ipc, exit=remove after remaining benchmark callers migrate to shared.ipc)
"""
from __future__ import annotations

import sys
from pathlib import Path

PORTAL_DIR = Path(__file__).resolve().parent
STACK_ROOT = PORTAL_DIR.parent
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

from shared.ipc import (  # noqa: E402
    API_STDIO_SCRIPT,
    DEFAULT_UDS_SOCKET as DEFAULT_UDS_SOCKET,
    MCP_STDIO_SCRIPT,
    STATE_PATH as TRANSPORT_STATE_FILE,
    VALID_MODES,
    LocalHttpSwitchSupervisor,
    StdioAsgiProxyClient,
    StdioMcpProxyClient,
    UdsAsgiProxyClient,
    _UnixHttpConnection,
    _uds_listening,
    get_api_stdio_bridge,
    get_api_uds_bridge,
    get_http_supervisor,
    get_local_transport,
    get_mcp_stdio_bridge,
    get_uds_socket_path,
    resolve_symon_python as _resolve_python,
    tcp_listening as _tcp_listening,
)

__all__ = [
    "API_STDIO_SCRIPT",
    "DEFAULT_UDS_SOCKET",
    "LocalHttpSwitchSupervisor",
    "MCP_STDIO_SCRIPT",
    "PORTAL_DIR",
    "STACK_ROOT",
    "StdioAsgiProxyClient",
    "StdioMcpProxyClient",
    "TRANSPORT_STATE_FILE",
    "UdsAsgiProxyClient",
    "VALID_MODES",
    "_UnixHttpConnection",
    "_resolve_python",
    "_tcp_listening",
    "_uds_listening",
    "get_api_stdio_bridge",
    "get_api_uds_bridge",
    "get_http_supervisor",
    "get_local_transport",
    "get_mcp_stdio_bridge",
    "get_uds_socket_path",
]
