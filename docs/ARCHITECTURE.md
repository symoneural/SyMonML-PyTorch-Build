# SyMoNeuRaL — Live Architecture

Commercial architecture overview for **SymonStack** (`Symon 27B` / `Qwen3.8-27B` `Apache-2.0` + `SSD-1B` Visual Engine + Open MCP Gateway). Network-specific residential IPs and secrets live strictly outside Git (`~/.config/`).

---

## 1. End-to-End Request Flow

1. Client hits `https://symoneural.com/` (web browser, OpenAI Bearer API client, or iPhone `SymonControl`).
2. **Caddy** (`caddy.service`, `*:80` & `*:443`) terminates TLS and proxies routes:
   - `/api/billing/webhook` -> Engine Webhook Edge (`127.0.0.1:9100`, verifies `Stripe-Signature` HMAC-SHA256)
   - `/docs*`, `/openapi.json*`, `/symon_links/*` -> `symon-links` (`127.0.0.1:65080`)
   - `/`, `/gallery*`, `/pricing*`, `/terms*`, `/privacy*`, `/symonchat*`, `/portal*`, `/administration*`, `/learn*`, `/api*`, `/v1*`, `/mcp*` -> Flask Portal (`127.0.0.1:8000`, `flush_interval -1` for unbuffered SSE)
3. **Flask Portal** (`127.0.0.1:8000`) serves the built React/Vite bundle (`portal/web/dist/`) with strict CSP & security headers and proxies `/api/*` + `/v1/*` to **FastAPI Engine** over a private Unix Domain Socket (`engine/api/data/symon-api.sock`, mode `0600`; the portal starts the engine API as a single uvicorn worker on it).
4. **Hybrid `uds` + `stdio` Inference Layer:**
   - [cpp_stdio_client.py](file:///home/google/SymonStack/engine/api/hooks/cpp_stdio_client.py) starts `engine/cpp/build/bin/symon-stdio` (`symon_stdio.cpp`, built against the llama.cpp server sources and CUDA libraries) on the first chat and drives it over stdin/stdout — no TCP port.
   - `Symon 27B` (`Symon-27B-IQ4_XS.gguf`, `Qwen3.8-27B` Apache-2.0 QLoRA + IMatrix calibration) runs on the `RTX 5070 Ti 16GB` with `CPP_GPU_LAYERS=999` and llama.cpp auto-fit (`--fit on --fit-target 384`), which decides at each load how many layers fit on the GPU (14,846 MiB VRAM at commissioning); 4,096-token context per chat, 2 chats at a time ([symon-27b.md §4](symon-27b.md#4-what-is-live-and-how-to-check-it)), with coordinated GPU leasing (`gpu_changer.py`) for on-demand `SSD-1B` image & Sigil renders (`500`–`750` tokens).
5. **Open MCP & Public Intelligence Gateway:**
   - [open_mcp_gateway.py](file:///home/google/SymonStack/engine/api/hooks/open_mcp_gateway.py) & [mcp_stdio_client.py](file:///home/google/SymonStack/engine/api/hooks/mcp_stdio_client.py) expose curated keyless remote MCP servers and local `stdio` public-intel providers (`symon-public-intel`) with private-network SSRF blocking (`127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`, `169.254/16`), dynamic per-request tool filtering, caching (`open_mcp_cache.sqlite`), and Privacy Mode enforcement (`Strict Local`, `Anonymous`, `Full`).
6. **Billing, Fair Queueing & First-Party `/suggest`:**
   - [billing_hook.py](file:///home/google/SymonStack/engine/api/hooks/billing_hook.py) enforces atomic pre-request token reservations (`SELECT ... WHERE balance >= reserve`), Stripe Checkout + idempotent HMAC webhook crediting + `charge.refunded`/`charge.dispute.created` clawback, and `$9 / $24 / $59` commercial packs.
   - [queue_guard.py](file:///home/google/SymonStack/engine/api/hooks/queue_guard.py) protects compute via per-customer concurrency & RPM caps, weighted Ultra lanes (`1.5x`), and Waiting Lounge SSE heartbeats.
   - [feedback_hook.py](file:///home/google/SymonStack/engine/api/hooks/feedback_hook.py) powers the zero-token `/suggest` customer feedback tool and centralized Admin Feedback Inbox.

---

## 2. Internal Service Architecture

| Transport / Bind | Component | Role | Code Path |
| :--- | :--- | :--- | :--- |
| `*:80` / `*:443` | Caddy (`caddy.service`) | Public TLS reverse proxy | `/etc/caddy/Caddyfile` |
| `127.0.0.1:8000` | Flask + Waitress (`portal/`) | Static SPA host + UDS proxy | [flask_app.py](file:///home/google/SymonStack/portal/flask_app.py) |
| Unix Socket `0600` (`symon-api.sock`) | FastAPI Engine (`engine/api/`) | Auth, billing, inference, MCP, `/suggest` | [app.py](file:///home/google/SymonStack/engine/api/app.py) |
| `stdio` pipe (no TCP port) | Native C++ / CUDA LLM (`engine/cpp/`) | `Symon 27B` (`IQ4_XS`) inference | [symon_stdio.cpp](file:///home/google/SymonStack/engine/cpp/symon_stdio.cpp) |
| `stdio` (JSON-RPC) | MCP Servers (`bridges/mcp-*`) | First-party tools + public intelligence | [stdio_server.py](file:///home/google/SymonStack/bridges/mcp-inputs/symon-public-intel/stdio_server.py) |
| `127.0.0.1:9000` / `:9001` | MinIO S3 (`minio.service`) | Artifact & SQLite backup object store | [backup_hook.py](file:///home/google/SymonStack/engine/api/hooks/backup_hook.py) |

---

## 3. Data Persistence & Recovery

* **SQLite WAL Databases (`engine/api/data/` — gitignored):**
  `symon_auth.sqlite3`, `symon_billing.sqlite3`, `symon_feedback.sqlite3`, `symon_memory.sqlite3`, `symon_dots.sqlite3`, `symon_ide_jobs.sqlite3`, and `open_mcp_cache.sqlite`.
* **Automated Online Hot Backups:**
  `backup_hook.py` performs consistent SQLite `sqlite3.Connection.backup()` snapshots with integrity checks, rotation, and restore verification (avoiding unsafe raw file copies under live WAL writes).

---

## 4. Architectural Methodology & Repository Coverage Register

* **Always-On Workspace Standard:** [`.agents/rules/architecture.md`](../.agents/rules/architecture.md), [`.agents/rules/git-checkpoints.md`](../.agents/rules/git-checkpoints.md), [`.agents/skills/symoneural-architecture/SKILL.md`](../.agents/skills/symoneural-architecture/SKILL.md), and [`.agents/skills/symoneural-progressive-development/SKILL.md`](../.agents/skills/symoneural-progressive-development/SKILL.md) govern recursive decomposition, explicit ownership, acyclic zone dependencies (`engine/` never imports `portal/` or `bridges/`), incremental refactoring with contemporaneous local Git checkpoints, and contract preservation across all repository layers.
* **Coverage Ledger:** Every first-party directory and component classification (`compliant`, `requires_refinement`, `exempt_with_justification`) lives in [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](ARCHITECTURAL-COVERAGE-REGISTER.md).
