"""Public facade for zone-neutral SymonStack local IPC (`stdio`, `uds`, `http` switch)."""
from __future__ import annotations

from .http_supervisor import LocalHttpSwitchSupervisor, get_http_supervisor
from .stdio_proxy import (
    StdioAsgiProxyClient,
    StdioMcpProxyClient,
    get_api_stdio_bridge,
    get_mcp_stdio_bridge,
)
from .transport_state import (
    API_STDIO_SCRIPT,
    DEFAULT_UDS_PATH,
    DEFAULT_UDS_SOCKET,
    MCP_STDIO_SCRIPT,
    STACK_ROOT,
    STATE_PATH,
    VALID_MODES,
    get_local_transport,
    get_uds_socket_path,
    resolve_symon_python,
    set_local_transport,
    tcp_listening,
    transport_status,
)
from .uds_proxy import UdsAsgiProxyClient, _UnixHttpConnection, _uds_listening, get_api_uds_bridge

__all__ = [
    "API_STDIO_SCRIPT",
    "DEFAULT_UDS_PATH",
    "DEFAULT_UDS_SOCKET",
    "LocalHttpSwitchSupervisor",
    "MCP_STDIO_SCRIPT",
    "STACK_ROOT",
    "STATE_PATH",
    "StdioAsgiProxyClient",
    "StdioMcpProxyClient",
    "UdsAsgiProxyClient",
    "VALID_MODES",
    "_UnixHttpConnection",
    "_uds_listening",
    "get_api_stdio_bridge",
    "get_api_uds_bridge",
    "get_http_supervisor",
    "get_local_transport",
    "get_mcp_stdio_bridge",
    "get_uds_socket_path",
    "resolve_symon_python",
    "set_local_transport",
    "tcp_listening",
    "transport_status",
]
