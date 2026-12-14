# Swarms AI Agent API, SymonOAuth Zero-Disk Runtime & Antigravity IDE MCP

SymonStack integrates the **Swarms Python SDK** (`swarms`) backed by **OpenAI/ChatGPT** and **Neon Postgres** persistence directly into the existing headless FastAPI engine (`engine/api/app.py`), paired with:
1. **`SymonOAuth` Custom Zero-Persistence Runtime** (`shared/auth/symonoauth.py`, `scripts/symonoauth.py`, `portal/app/linux/symonoauth/app.py`) — interactive credential entry -> live authentication -> immediate in-memory credential shredding, with zero secrets saved on disk or in KWallet, plus a reversible KDE Plasma 6 **KRunner replacement**.
2. **Antigravity IDE stdio MCP Server** (`bridges/mcp-outputs/swarms-mcp/`) — exposes `run_swarms_agent` and `get_swarms_run` by forwarding authenticated requests directly to `/api/swarms/runs` without duplicating business logic or storing tokens in `mcp_config.json`.

## Architecture

```text
User (Alt+Space PyQt6 SymonOAuth Overlay or TTY `scripts/symonoauth.py`)
  └─ Enters credentials (zero echo, zero KWallet, zero disk)
       └─ Authenticates live -> IMMEDIATELY shreds raw password buffer (ctypes.memset)
            └─ Serves short-lived RAM-only session over:
                 • tmpfs AF_UNIX socket (`$XDG_RUNTIME_DIR/symonoauth-<uid>/broker.sock`, 0600, SO_PEERCRED)
                 • OR one-shot anonymous pipe FD (`SYMONOAUTH_FD`, closed & scrubbed on read)
                 • Auto-shreds & revokes (`/api/auth/logout`) on TTL expiry or Shred

Antigravity IDE / agy CLI (stdio MCP — ZERO tokens in mcp_config.json)
  └─ bridges/mcp-outputs/swarms-mcp/server.py
       ├─ tool: run_swarms_agent  ──► POST /api/swarms/runs
       └─ tool: get_swarms_run    ──► GET  /api/swarms/runs/{run_id}
                                            │  (RAM-only SymonOAuth session cookie or Bearer token)
                                            ▼
SymonStack Portal (:8000, Flask proxy) ──► FastAPI Engine (`engine/api/app.py`)
                                            └─ engine/api/routes/swarms.py
                                                 └─ SwarmsService (`engine/api/hooks/swarms_runner.py`)
                                                      ├─ SwarmsAgentRunner (Swarms SDK -> OpenAI, off-event-loop)
                                                      └─ SwarmsRunStore (`engine/api/hooks/swarms_store.py` -> Neon Postgres)
```

---

## 1. Zero-Disk SymonOAuth Custom Runtime & KRunner Replacement

### Security Model & Honest Boundary
- **Zero files on disk:** No `.env` files, no KWallet entries, no command history, and no static tokens in `~/.gemini/config/mcp_config.json`.
- **Linux memory hardening:** `harden_process_memory()` disables core dumps (`RLIMIT_CORE = (0, 0)`) and sets `prctl(PR_SET_DUMPABLE, 0)` to block core dumps and non-root `ptrace` inspection.
- **Immediate shred + active revocation:** Raw login passwords are zeroized in place (`ctypes.memset` on `SecretBuffer` `bytearray` + `gc.collect()`) immediately inside `authenticate_symon_session()`. On TTL expiry, `Ctrl+C`, or **Shred & Revoke Now**, the runtime calls `POST /api/auth/logout`, wipes every `SecretBuffer` in RAM, and unlinks the `tmpfs` socket.
- **CPython honesty note:** Short-lived immutable Python `str` objects created while passing a value into third-party libraries (`swarms`, `psycopg`, `urllib`) remain on the Python heap until garbage-collected; `PR_SET_DUMPABLE=0`, `RLIMIT_CORE=0`, tight scopes, `ctypes.memset` on owned buffers, `gc.collect()`, and server-side session revocation minimize RAM exposure and ensure zero disk persistence.

### Replacing KRunner on KDE Plasma 6 (Reversible)
Preview first, then apply only when ready (backs up `~/.config/kglobalshortcutsrc` and masks `plasma-krunner.service` so `Alt+Space` / `Alt+F2` launches the PyQt6 SymonOAuth overlay):

```bash
bash scripts/symonoauth_replace_krunner.sh --dry-run
bash scripts/symonoauth_replace_krunner.sh --apply --yes-approved
# Revert anytime:
bash scripts/symonoauth_replace_krunner.sh --rollback
```

### Terminal / SSH Usage (Same Zero-Disk Runtime)
```bash
# Start a RAM-only session broker (prompts masked credentials, authenticates, shreds raw password):
python3 scripts/symonoauth.py session --api-url http://127.0.0.1:8000 --ttl 1800 --key DATABASE_URL --key OPENAI_API_KEY

# Check status (key names & remaining TTL only — never prints values):
python3 scripts/symonoauth.py status

# Immediately revoke server session and zeroize all RAM buffers:
python3 scripts/symonoauth.py shred

# One-shot pipe FD execution (zero secrets in disk, argv, or /proc/<pid>/environ):
python3 scripts/symonoauth.py exec --key DATABASE_URL -- .venv/bin/python scripts/migrate_swarms_db.py
```

---

## 2. Environment Variables (Injected in RAM Only)

Reference [`.env.example`](../.env.example). Non-secret tuning parameters may live in service config; secret values (`DATABASE_URL`, `OPENAI_API_KEY`, `SYMON_SESSION_COOKIE`, `SYMON_API_TOKEN`) should be injected strictly in RAM via SymonOAuth:

| Variable | Secret? | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `DATABASE_URL` | **Yes** | — | Neon Postgres DSN (`sslmode=require` is enforced automatically for `*.neon.tech` hosts). |
| `OPENAI_API_KEY` | **Yes** | — | OpenAI API key consumed by the Swarms SDK (`Agent(..., llm_api_key=...)`). |
| `OPENAI_MODEL` | No | `gpt-4o-mini` | Server-controlled OpenAI/ChatGPT model name. Never client-overridable (`extra="forbid"`). |
| `SWARMS_DEFAULT_MAX_LOOPS` | No | `1` | Server-bounded Swarms loop cap (`1`–`5`). |
| `SWARMS_MAX_CONCURRENT_RUNS` | No | `4` | Max concurrent worker-thread agent executions (`1`–`32`). |
| `SYMON_API_URL` | No | `http://127.0.0.1:9100` | Base URL (`http://127.0.0.1:8000` via Portal proxy in default `stdio` mode, or `http://127.0.0.1:9100` in `http` mode). |
| `SWARMS_MCP_TIMEOUT_SEC` | No | `120` | HTTP request timeout in seconds for MCP API calls (`5`–`600`). |
| `SYMON_SESSION_COOKIE` / `SYMON_API_TOKEN` | **Yes** | — | Resolved dynamically from the active SymonOAuth RAM broker or one-shot `SYMONOAUTH_FD` pipe (no static token needed in `mcp_config.json`). |

---

## 3. Database Schema & Safe Migrations

Migrations live under `engine/api/migrations/` and are tracked in `schema_migrations` under a PostgreSQL transaction advisory lock (`pg_advisory_xact_lock`):
- `engine/api/migrations/001_create_swarms_runs.sql` creates `swarms_runs` and owner/status indexes.
- Apply explicitly without writing `DATABASE_URL` to disk:
  ```bash
  python3 scripts/symonoauth.py exec --key DATABASE_URL -- .venv/bin/python scripts/migrate_swarms_db.py
  ```

---

## 4. Authenticated API Endpoints

Both routes require authentication via SymonStack session cookie (`symon_session`) or Bearer token. Customers can only read runs they created (`404` on other users' IDs); `owner`/`admin` callers can inspect any run. All responses include `Cache-Control: no-store`.

- **`POST /api/swarms/runs`** — Starts a Swarms agent run. Returns **`202 Accepted`** (`status: "queued"`) by default while executing off-event-loop via `asyncio.to_thread`, or **`200 OK`** when `wait: true`. Rejects client `model` / `model_name` fields (`422`) and records sanitized failures (`"Agent execution failed."`) without exposing internal errors.
- **`GET /api/swarms/runs/{run_id}`** — Returns persisted run fields (`id`, `task`, `agent_name`, `model_name`, `status`, `result`, `error_message`, `created_at`, `started_at`, `completed_at`, `updated_at`).

---

## 5. Antigravity IDE MCP Configuration (Zero Static Secrets)

Add `symon-swarms` to **`~/.gemini/config/mcp_config.json`** with **no secrets in the file** — authentication is pulled dynamically from your live RAM-only SymonOAuth session:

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
.venv/bin/python -m unittest -v tests/test_symonoauth_runtime.py tests/test_swarms_agent_integration.py
.venv/bin/python bridges/mcp-outputs/verify_outputs.py
bash scripts/symonoauth_replace_krunner.sh --dry-run
```
