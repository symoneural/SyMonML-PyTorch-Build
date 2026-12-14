# Swarms AI Agent API & Antigravity IDE MCP Integration

SymonStack integrates the **Swarms Python SDK** (`swarms`) backed by **OpenAI/ChatGPT** and **Neon Postgres** persistence directly into the existing headless FastAPI engine (`engine/api/app.py`), with a companion **Antigravity IDE stdio MCP server** (`bridges/mcp-outputs/swarms-mcp/`).

## Architecture

```text
Antigravity IDE / agy CLI (stdio MCP)
  └─ bridges/mcp-outputs/swarms-mcp/server.py
       ├─ tool: run_swarms_agent  ──► POST /api/swarms/runs
       └─ tool: get_swarms_run    ──► GET  /api/swarms/runs/{run_id}
                                            │  (Authorization: Bearer <SYMON_API_TOKEN>)
                                            ▼
SymonStack Portal (:8000, Flask proxy) ──► FastAPI Engine (`engine/api/app.py`)
                                            └─ engine/api/routes/swarms.py
                                                 └─ SwarmsService (`engine/api/hooks/swarms_runner.py`)
                                                      ├─ SwarmsAgentRunner (Swarms SDK -> OpenAI, off-event-loop)
                                                      └─ SwarmsRunStore (`engine/api/hooks/swarms_store.py` -> Neon Postgres)
```

- **Strict layer ownership:** Domain adapters live in `engine/api/hooks/`, SQL migrations in `engine/api/migrations/`, HTTP contracts in `engine/api/schemas.py` and `engine/api/routes/swarms.py`, operational migration CLI in `scripts/migrate_swarms_db.py`, and the IDE MCP bridge in `bridges/mcp-outputs/swarms-mcp/`.
- **Zero duplicated business logic:** The Antigravity MCP server never imports `engine/`, never touches Postgres directly, and never calls OpenAI directly — it forwards authenticated HTTP requests to `/api/swarms/runs`.
- **Non-blocking async execution:** Both Neon Postgres queries and Swarms SDK agent executions run inside worker threads via `asyncio.to_thread` (with bounded concurrency via `SWARMS_MAX_CONCURRENT_RUNS`), keeping FastAPI's async event loop responsive.
- **Server-side model control & error hygiene:** `SwarmsRunCreateRequest` uses `extra="forbid"`, so clients cannot pass `model`, `model_name`, or API credentials. Runtime failures are recorded in `swarms_runs.error_message` with sanitized public messages (`"Agent execution failed."`) rather than raw tracebacks or upstream secrets.

---

## 1. Environment Configuration (Neon Postgres & OpenAI)

Store real secrets **outside Git** (for example `~/.config/symon/swarms.env` with `chmod 600`) and reference [`.env.example`](../.env.example):

| Variable | Required | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | Yes (server) | — | Neon Postgres DSN (`postgresql://...neon.tech/neondb?sslmode=require`). `sslmode=require` is automatically appended for `*.neon.tech` hosts if omitted. |
| `OPENAI_API_KEY` | Yes (server) | — | OpenAI API key consumed by the Swarms SDK (`Agent(..., llm_api_key=...)`). |
| `OPENAI_MODEL` | No (server) | `gpt-4o-mini` | Server-controlled OpenAI/ChatGPT model name passed to Swarms `Agent`. Never client-overridable. |
| `SWARMS_DEFAULT_MAX_LOOPS` | No (server) | `1` | Server-bounded Swarms loop cap (`1`–`5`). |
| `SWARMS_MAX_CONCURRENT_RUNS` | No (server) | `4` | Max concurrent worker-thread agent executions (`1`–`32`). |
| `SYMON_API_URL` | Yes (MCP) | `http://127.0.0.1:9100` | Base URL of SymonStack (`http://127.0.0.1:8000` via Portal proxy in default `stdio` transport mode, or `http://127.0.0.1:9100` in `http` transport mode). |
| `SYMON_API_TOKEN` | Yes (MCP) | — | SymonStack Bearer token (`symon_live_*` customer API key or owner/admin token). Falls back to `SYMON_ADMIN_TOKEN` if unset. |
| `SWARMS_MCP_TIMEOUT_SEC` | No (MCP) | `120` | HTTP request timeout in seconds for MCP API calls (`5`–`600`). |

To load `~/.config/symon/swarms.env` into the systemd service when deploying, add `EnvironmentFile=-%h/.config/symon/swarms.env` in a systemd user drop-in rather than putting secrets in the repository.

---

## 2. Database Schema & Safe Migrations

Migrations live under `engine/api/migrations/` and are tracked in `schema_migrations` using a transaction-scoped PostgreSQL advisory lock (`pg_advisory_xact_lock`) so concurrent startups never race:

- `engine/api/migrations/001_create_swarms_runs.sql` creates `swarms_runs` (`id UUID PRIMARY KEY`, `owner_user_id`, `owner_email`, `task`, `agent_name`, `system_prompt`, `model_name`, `status`, `result`, `error_message`, `created_at`, `started_at`, `completed_at`, `updated_at`) plus owner and status indexes.

Run migrations explicitly against Neon before serving traffic (they also run idempotently on first Swarms store access):

```bash
set -a && source ~/.config/symon/swarms.env && set +a
.venv/bin/python scripts/migrate_swarms_db.py
```

---

## 3. Authenticated API Endpoints

All endpoints require authentication via SymonStack's standard session cookie (`symon_session`) or `Authorization: Bearer <token>` (customer `symon_live_*` key, scoped admin token, or `SYMON_ADMIN_TOKEN`). Customer callers can only read runs they created (`404` on other users' IDs); `owner`/`admin` callers can inspect any run.

### `POST /api/swarms/runs`

Starts a Swarms agent run. Returns **`202 Accepted`** with `status: "queued"` by default (`wait: false`) while execution runs in the background worker pool, or **`200 OK`** with the completed/failed run when `wait: true`.

```bash
curl -sS -X POST http://127.0.0.1:8000/api/swarms/runs \
  -H "Authorization: Bearer ${SYMON_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "task": "Summarize the three main risks in migrating to serverless Postgres.",
    "agent_name": "Architecture-Reviewer",
    "system_prompt": "Be concise and technical.",
    "wait": false
  }'
```

### `GET /api/swarms/runs/{run_id}`

Retrieves a persisted run by UUID (`id`, `task`, `agent_name`, `model_name`, `status`, `result`, `error_message`, `created_at`, `started_at`, `completed_at`, `updated_at`).

```bash
curl -sS http://127.0.0.1:8000/api/swarms/runs/<RUN_UUID> \
  -H "Authorization: Bearer ${SYMON_API_TOKEN}"
```

---

## 4. Antigravity IDE MCP Configuration

Add the Swarms stdio MCP server to **`~/.gemini/config/mcp_config.json`** (shared by Antigravity IDE, Antigravity App, and `agy` CLI). Replace the placeholder token locally — never commit real tokens:

```json
{
  "mcpServers": {
    "symon-swarms": {
      "command": "/home/google/SymonStack/bridges/mcp-outputs/swarms-mcp/run_mcp_stdio.sh",
      "args": [],
      "env": {
        "SYMON_API_URL": "http://127.0.0.1:8000",
        "SYMON_API_TOKEN": "<YOUR_SYMON_BEARER_TOKEN>",
        "SWARMS_MCP_TIMEOUT_SEC": "120"
      }
    }
  }
}
```

> **Note:** Keep `SYMON_API_URL` pointed at `http://127.0.0.1:8000` when SymonStack runs in its default `stdio` transport mode (Portal Flask proxy), or `http://127.0.0.1:9100` when `engine/api` runs directly in `http` transport mode.

### Exposed MCP Tools

- **`run_swarms_agent`** — Inputs: `task` (required), `agent_name` (optional), `system_prompt` (optional), `agent_description` (optional), `wait` (optional boolean, default `false`). Calls `POST /api/swarms/runs`.
- **`get_swarms_run`** — Inputs: `run_id` (required UUID). Calls `GET /api/swarms/runs/{run_id}`.

---

## 5. Verification

```bash
.venv/bin/python -m unittest -v tests/test_swarms_agent_integration.py
.venv/bin/python bridges/mcp-outputs/verify_outputs.py
.venv/bin/ruff check engine/api/hooks/swarms_store.py engine/api/hooks/swarms_runner.py engine/api/routes/swarms.py bridges/mcp-outputs/swarms-mcp scripts/migrate_swarms_db.py tests/test_swarms_agent_integration.py
.venv/bin/mypy engine/api/hooks/swarms_store.py engine/api/hooks/swarms_runner.py engine/api/routes/swarms.py bridges/mcp-outputs/swarms-mcp/client.py bridges/mcp-outputs/swarms-mcp/server.py scripts/migrate_swarms_db.py
```
