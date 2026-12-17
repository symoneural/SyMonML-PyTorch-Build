# bridges/mcp-outputs/ — Symon as MCP Server (Tools Exported by Symon)

This directory owns **MCP Outputs**: tools, telemetry, memory, and inference endpoints that **Symon exposes as an MCP server** to IDEs, Antigravity, Cursor, Claude Code, and local agents.

- **Runtime servers**:
  - `bridges/mcp-outputs/symon-mcp/` — Core Symon MCP server (HTTP + SSE on port `9300`, plus stdio transport).
  - `bridges/mcp-outputs/symon-cuda-docs/` — Offline read-only CUDA 13.5 & pinned NVIDIA reference trees MCP server (SQLite FTS5 BM25 over `stdio`).
- **`servers.json`** — Declarative catalog of Symon's exported MCP servers and tool surface (`symon-mcp` + `symon-cuda-docs`).
- **`run_server.sh`** — Starts the HTTP/SSE MCP Output Server (`symon-mcp/run_mcp_http.sh`).
- **`verify_outputs.py`** — Verifies exported MCP server metadata and tool schema integrity.
