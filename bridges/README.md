# bridges/ — Separated MCP Inputs (Client) vs MCP Outputs (Server)

SymonStack cleanly separates **inbound tool consumption** from **outbound MCP tool hosting**:

| Direction | Directory | Role | Backing Runtime |
| --- | --- | --- | --- |
| **MCP Inputs** | `bridges/mcp-inputs/` | **Symon as MCP Client** — external MCP servers and read-only connectors consumed by Symon | Server-side `ConnectorRegistry` (`engine/api/hooks/connector_hook.py`) & `GET /api/chat/connectors` |
| **MCP Outputs** | `bridges/mcp-outputs/` | **Symon as MCP Server** — Symon capabilities exposed out to IDEs/agents over HTTP, SSE, and stdio | `bridges/mcp-outputs/symon-mcp/` on port `9300` (`http_server.py`, `stdio_server.py`, `tools.py`) |

## Security & Boundary Rules
1. Keep one-line **`PORT`** files in server directories (`bridges/mcp-outputs/symon-mcp/PORT` -> `9300`) so `scripts/ports.sh` discovers every listener automatically.
2. Zero cross-zone Python imports between `engine/` and `bridges/` — communication happens strictly over HTTP/JSON/stdio.
3. Never treat browser-side bookmark state (`PluginPickerDialog`) as a connected **MCP Input**; server-side grounding comes exclusively from `ConnectorRegistry` / `bridges/mcp-inputs/`.
4. **MCP Outputs** (`POST /mcp`, `GET /mcp/sse`, `GET /mcp/tools`) remain admin/owner-gated behind `portal/flask_app.py` (`SYMON_REQUIRE_AUTH=1` / remote host) and read-only MinIO guards (`sync_minio_artifact` refuses push/pull).
