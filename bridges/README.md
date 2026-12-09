# bridges/ — Client↔Server Crossovers & MCP Servers (Ports 9300–9399)

Whenever an application acts as a **client** to an upstream service (local API, Kalshi, Weather, MinIO, IPTV, etc.) AND a **server** exposing clean tools/endpoints (`MCP stdio`, `MCP HTTP/SSE`, or REST) to your models or portal, it lives here.

## Convention for every bridge folder
1. Put a single-line **`PORT`** file in the bridge root (e.g., `9300`, `9301`, `9302`...) so `bash ~/SymonStack/scripts/ports.sh` automatically discovers and monitors it.
2. Keep upstream connectors in `hooks/` (zero cross-folder Python imports!).
3. Provide both `stdio_server.py` (for CLI/agent pipes) and `http_server.py` (for HTTP/SSE & `portal/`).

## Assigned Bridge Ports
- `9300` — `bridges/symon-mcp/` (Core SyMoNeuRaL model, memory, MinIO & GPU telemetry MCP)
- `9301` — `bridges/kalshi/` *(reserved slot — upstream Kalshi client → local MCP server)*
- `9302` — `bridges/weather/` *(reserved slot — upstream Weather client → local MCP server)*
