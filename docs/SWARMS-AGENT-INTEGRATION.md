# Swarms AI Agent API & Antigravity IDE MCP

SymonStack integrates the **Swarms Python SDK** (`swarms`) backed by **OpenAI/ChatGPT** and **Neon Postgres** persistence directly into the existing headless FastAPI engine (`engine/api/app.py`), paired with the **Antigravity IDE stdio MCP Server** (`bridges/mcp-outputs/swarms-mcp/`) exposing `run_swarms_agent` and `get_swarms_run` over authenticated HTTP to `/api/swarms/runs`.

> *Note:* The legacy custom `SymonOAuth` runtime (`shared/auth/symonoauth.py`) was retired on `2026-12-16` in favor of standard runtime environment injection (`~/.config/symon/` `0600` files) and standard **GitHub OAuth 2.0** (`docs/auth/GITHUB-OAUTH.md`).

## Architecture

```text
Antigravity IDE / agy CLI (stdio MCP)
  └─ bridges/mcp-outputs/swarms-mcp/server.py
       ├─ tool: run_swarms_agent  ──► POST /api/swarms/runs
       └─ tool: get_swarms_run    ──► GET  /api/swarms/runs/{run_id}
                                            │  (SYMON_API_TOKEN / SYMON_ADMIN_TOKEN / session cookie)
                                            ▼
SymonStack Portal (:8000, Flask proxy) ──► FastAPI Engine (`engine/api/app.py`)
                                            └─ engine/api/routes/swarms.py
                                                 └─ SwarmsService (`engine/api/hooks/swarms_runner.py`)
                                                      ├─ SwarmsAgentRunner (Swarms SDK -> OpenAI, off-event-loop)
                                                      └─ SwarmsRunStore (`engine/api/hooks/swarms_store.py` -> Neon Postgres)
```

---

## 1. Environment Variables (Runtime Only — Never Committed)

Never commit `.env` or `.env.example` files into Git. Supply runtime variables exclusively via the encrypted Symon Host Keyring (`~/.config/symon/keyring.vault`, `0600`) or systemd process environment:

| Variable | Secret? | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | **Yes** | — | Neon Postgres DSN (`sslmode=require` is enforced automatically for `*.neon.tech` hosts). |
| `OPENAI_API_KEY` | **Yes** | — | OpenAI API key consumed by the Swarms SDK (`Agent(..., llm_api_key=...)`). |
| `OPENAI_MODEL` | No | `gpt-4o-mini` | Server-controlled OpenAI/ChatGPT model name. Never client-overridable (`extra="forbid"`). |
| `SWARMS_DEFAULT_MAX_LOOPS` | No | `1` | Server-bounded Swarms loop cap (`1`–`5`). |
| `SWARMS_MAX_CONCURRENT_RUNS` | No | `4` | Max concurrent worker-thread agent executions (`1`–`32`). |
| `SYMON_API_URL` | No | `http://127.0.0.1:9100` | Base URL (`http://127.0.0.1:8000` via Portal proxy in default `stdio` mode, or `http://127.0.0.1:9100` in `http` mode). |
| `SWARMS_MCP_TIMEOUT_SEC` | No | `120` | HTTP request timeout in seconds for MCP API calls (`5`–`600`). |
| `SYMON_SESSION_COOKIE` / `SYMON_API_TOKEN` | **Yes** | — | Runtime environment secret for authenticated `/api/swarms/runs` calls. |

---

## 3. Database Schema & Safe Migrations

Migrations live under `engine/api/migrations/` and are tracked in `schema_migrations` under a PostgreSQL transaction advisory lock (`pg_advisory_xact_lock`):
- `engine/api/migrations/001_create_swarms_runs.sql` creates `swarms_runs` and owner/status indexes.
- `SwarmsRunStore.ensure_schema()` (`engine/api/hooks/swarms_store.py`) applies pending migrations idempotently on first use.

---

## 4. Authenticated API Endpoints

Both routes require authentication via SymonStack session cookie (`symon_session`) or Bearer token. Customers can only read runs they created (`404` on other users' IDs); `owner`/`admin` callers can inspect any run. All responses include `Cache-Control: no-store`.

- **`POST /api/swarms/runs`** — Starts a Swarms agent run. Returns **`202 Accepted`** (`status: "queued"`) by default while executing off-event-loop via `asyncio.to_thread`, or **`200 OK`** when `wait: true`. Rejects client `model` / `model_name` fields (`422`) and records sanitized failures (`"Agent execution failed."`) without exposing internal errors.
- **`GET /api/swarms/runs/{run_id}`** — Returns persisted run fields (`id`, `task`, `agent_name`, `model_name`, `status`, `result`, `error_message`, `created_at`, `started_at`, `completed_at`, `updated_at`).

---

## 5. Antigravity IDE MCP Configuration (Zero Static Secrets)

Add `symon-swarms` to **`~/.gemini/config/mcp_config.json`** and supply auth strictly via runtime environment:

```json
{
  "mcpServers": {
    "symon-swarms": {
      "command": "/home/google/SymonStack/bridges/mcp-outputs/swarms-mcp/run_mcp_stdio.sh",
      "args": [],
      "env": {
        "SYMON_API_URL": "http://127.0.0.1:8000",
        "SWARMS_MCP_TIMEOUT_SEC": "120"
      }
    }
  }
}
```

### Exposed MCP Tools
- **`run_swarms_agent`** — Inputs: `task` (required), `agent_name`, `system_prompt`, `agent_description`, `wait` (default `false`). Delegates to `POST /api/swarms/runs`.
- **`get_swarms_run`** — Inputs: `run_id` (required UUID). Delegates to `GET /api/swarms/runs/{run_id}`.

---

## 6. Verification

```bash
.venv/bin/python -m unittest -v tests/test_swarms_agent_integration.py
.venv/bin/python bridges/mcp-outputs/verify_outputs.py
```
