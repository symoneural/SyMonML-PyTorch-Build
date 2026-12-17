# bridges/mcp-outputs/ — Symon as MCP Server (Tools Exported by Symon)

This directory owns **MCP Outputs**: tools, telemetry, memory, and inference endpoints that **Symon exposes as an MCP server** to IDEs, Antigravity, Cursor, Claude Code, and local agents.

- **Runtime server**:
  - `bridges/mcp-outputs/symon-mcp/` — Core Symon MCP server (HTTP + SSE on port `9300`, plus stdio transport).
- **`servers.json`** — Declarative catalog of Symon's exported MCP servers and tool surface (`generate`, `chat`, `teach_correction`, `search_memory`, `memory_stats`, `model_status`, `cpp_status`, `gpu_telemetry`, `list_minio_artifacts`).
- **`run_server.sh`** — Starts the HTTP/SSE MCP Output Server (`symon-mcp/run_mcp_http.sh`).
- **`verify_outputs.py`** — Verifies exported MCP server metadata and tool schema integrity.
