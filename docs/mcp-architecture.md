# SyMoNeuRaL MCP & HTTP API Architecture — Inputs vs. Outputs

SymonStack cleanly separates **inbound client integrations** from **outbound hosted servers** across both **MCP** (`bridges/`) and **HTTP/REST APIs** (`engine/api/`).

---

## 1. MCP Inputs vs. Outputs (`bridges/`)

### MCP Inputs — Symon as MCP Client (`bridges/mcp-inputs/`)
- **Purpose:** External MCP servers consumed upstream by Symon during chat.
- **Files:**
  - `bridges/mcp-inputs/clients.json` — declarative connector catalog (`kalshi_mcp`, `web_search`, reserved slots `:9301` / `:9302`)
  - `bridges/mcp-inputs/verify_inputs.py` — client invariant checker
  - `engine/api/hooks/connector_hook.py` — runtime `ConnectorRegistry` enforcing session-scoped truth & read-only execution records

### MCP Outputs — Symon as MCP Server (`bridges/mcp-outputs/symon-mcp/`)
- **Purpose:** Local SyMoNeuRaL tools exported outward over MCP HTTP/SSE (`:9300`) and stdio.
- **Files:**
  - `bridges/mcp-outputs/servers.json` — exported server descriptor
  - `bridges/mcp-outputs/run_server.sh` — starts `:9300` HTTP/SSE server
  - `bridges/mcp-outputs/verify_outputs.py` — verifies exported tool definitions
  - `bridges/mcp-outputs/symon-mcp/` — backing JSON-RPC 2.0 server (`generate`, `chat`, `teach_correction`, `search_memory`, `memory_stats`, `list_minio_artifacts`, `sync_minio_artifact`)
- **Security Gate:** `portal/flask_app.py` gates `/mcp*` behind Owner/Admin authentication when remote or `SYMON_REQUIRE_AUTH=1`.

---

## 2. HTTP API Inputs vs. Outputs (`engine/api/`)

### API Inputs — Symon as HTTP API Client (`engine/api/inputs/`)
- **Purpose:** External REST APIs consumed upstream by Symon (`clients.json`, `base.py`, `registry.py`). Secrets load from environment variables only and are never returned in API payloads.
- **Configured Adapters:**
  - `anthropic_api` (`https://api.anthropic.com/v1`, `ANTHROPIC_API_KEY`) — Anthropic Messages API
  - `openai_api` (`https://api.openai.com/v1`, `OPENAI_API_KEY`) — OpenAI Responses/Chat API
  - `kalshi_api` (`https://api.elections.kalshi.com/trade-api/v2`, optional `KALSHI_API_KEY`) — Read-only Kalshi market status & markets feed
  - `weather_api` (`https://api.open-meteo.com/v1`, no key) — Public Open-Meteo weather forecast client
  - `huggingface_api` (`https://huggingface.co/api`, optional `HF_TOKEN`) — Read-only Hub repo/model card metadata

### API Outputs — Symon as HTTP API Server (`engine/api/outputs/` + `engine/api/app.py`)
- **Purpose:** FastAPI endpoints exported by Symon on port `:9100`: OpenAI-compatible inference (`/v1/models`, `/v1/chat/completions`), read-only per-model monitoring (`/api/training/models/{id}/monitor`), Admin model commissioning toggles (`/api/admin/models`), auth/billing, and architecture introspection (`GET /api/mcp/architecture`, `GET /api/apis/architecture`).
- **WebUI View:** `/portal/mcp/` renders both MCP and HTTP API Inputs vs. Outputs side-by-side.
