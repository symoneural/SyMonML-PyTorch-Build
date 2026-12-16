# bridges/mcp-inputs/ — Symon as MCP Client (Upstream Tools Consumed by Symon)

This directory owns **MCP Inputs**: external MCP servers and connectors that **Symon calls as a client** during chat/tool execution.

- **`clients.json`** — Declarative catalog of supported upstream MCP clients (`kalshi_mcp` reference endpoint, `web_search`, and `xweather_mcp` -> `symon-weather/`).
- **`symon-weather/`** — Integrated first-party Xweather read-only MCP stdio server (`resolve_place`, `current_conditions`, `daily_forecast`).
- **`verify_inputs.py`** — Offline/runtime checker confirming all upstream MCP clients default to honest `not_configured` / read-only grounding when not wired, rather than letting Symon hallucinate tool execution.

Runtime enforcement lives upstream of generation in `engine/api/hooks/connector_hook.py` (`ConnectorRegistry`) and is inspectable via `GET /api/mcp/architecture` or `/portal/mcp/`.
