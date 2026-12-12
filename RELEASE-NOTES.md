# SyMoNeuRaL / SymonStack — Commercial Release Notes (2026-12-12)

**Rollback Point:** Tag `pre-release-2026-12-12` (`1071b1b` on `main`) · Live deploy snapshot backup preserved in `.deploy-backup/`.

---

## Highlights

### 1. Primary Model & Hybrid UDS + `stdio` Serving (`Symon 27B`)
- Upgraded production serving to **`Symon 27B`** (`Symon-27B-IQ4_XS.gguf`, fine-tuned from `Apache-2.0` `Qwen/Qwen3.8-27B` with `llama-imatrix` calibration, `CPP_GPU_LAYERS=999` on RTX 5070 Ti 16GB).
- Transitioned local inter-process communication from TCP loopback proxies to private **Unix Domain Socket (`symon-api.sock`, mode `0600`)** + **`stdio` JSON-RPC/C++ IPC** (`engine/cpp/symon_stdio.cpp`, `engine/api/stdio_server.py`, `portal/stdio_bridge.py`).
- Consolidated multi-language SDKs under [`bridges/sdks/`](bridges/sdks/README.md) with active support for Python, TypeScript, Rust, and Swift (`SymonKit`), while preserving experimental Go, C++20, and WASI implementations under `bridges/sdks/experimental/`.

### 2. Editorial Chat UI, Alignment & First-Party `/suggest` Tool
- Refined warm charcoal (`#171715`) & off-white (`#eceae4`) typography in [apple-dark.css](portal/web/src/styles/apple-dark.css) and [RichMessageRenderer.jsx](portal/web/src/components/RichMessageRenderer.jsx) with offline-bundled `KaTeX` math (`katex@0.19.1`), GFM tables, pure-React syntax highlighting, and compact controls.
- Aligned `.turn.assistant` prose/code/tables/math flush edge-to-edge with the `720px` composer column (`scrollbar-gutter: stable both-edges` symmetry; verified `0px` left/right delta on `1440px` desktop and `390px` mobile).
- Added **`/suggest`** (`engine/api/hooks/feedback_hook.py`, `SuggestCard.jsx`, sidebar `/suggest` triggers in both signed-out and signed-in drawers, slash-command autocomplete, zero-token enforcement, 24h duplicate guard, burst/daily IP rate limiting, opt-in conversation context sharing, and centralized Owner/Admin Feedback Inbox at `/administration/feedback/`).

### 3. Open MCP & Public Intelligence Gateway
- Integrated keyless remote MCP servers and self-hosted `stdio` providers ([symon-public-intel](bridges/mcp-inputs/symon-public-intel/stdio_server.py), [open_mcp_gateway.py](engine/api/hooks/open_mcp_gateway.py)) with strict private-network SSRF protection, dynamic per-request tool filtering, SQLite caching, and configurable customer privacy modes (`Strict Local`, `Anonymous`, `Full`).

### 4. Security Hardening, Billing Integrity & Resilience
- **Auth & HTTP Hardening:** Added sliding-window brute-force rate limiting (`429 Retry-After`) on `/api/auth/login` and `/api/auth/register` ([app.py](engine/api/app.py)), strict CSRF same-origin enforcement, `Cache-Control: no-store` on auth/billing JSON routes, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, and `frame-ancestors 'none'` CSP headers ([flask_app.py](portal/flask_app.py)).
- **Compute Endpoint & Metering Parity:** Closed unauthenticated access on `POST /api/sigils/*`, `POST /api/voice/*`, and `POST /api/live/*`; added atomic token reservations (`25` tokens CPU cutout, `image_token_cost` `500`/`750` GPU render/redraw) with automatic refund on failure.
- **Stripe Checkout & Managed Payments Compatibility:** Updated token pack catalog (`$9` Starter `350,000` / `$24` Pro `1,200,000` / `$59` Studio `3,500,000`), added required `product_data[tax_code]` (`txcd_10105001`) for Stripe Managed Payments dynamic sessions, enforced idempotent webhook crediting + `charge.refunded`/`charge.dispute.created` clawback, and rejected `livemode=False` webhooks while live keys are configured ([billing_hook.py](engine/api/hooks/billing_hook.py)).
- **Resilience & Repo Hygiene:** Added online SQLite WAL hot backups ([backup_hook.py](engine/api/hooks/backup_hook.py)), fair queue / Ultra (`1.5x`) lane scheduling ([queue_guard.py](engine/api/hooks/queue_guard.py)), scrubbed residential WAN/LAN IPs from tracked files/datasets, and excluded model weights, SQLite DBs, build outputs, and personal network sheets via [.gitignore](.gitignore).

---

## Final Release Verification Results

- **Python Unit, Billing, Security & Headless Browser Suites (`tests/test_*.py`):** `27 / 27` PASS (`114.6s`)
- **Training & Engine Suite (`training/test_all.py`):** `11 / 11` PASS (`44.5s`)
- **Deploy Safety Preflight (`scripts/test-preflight.sh`):** `23 / 23` PASS
- **Multi-SDK Test Suites:** Python SDK `1 / 1` PASS · TypeScript SDK `1 / 1` PASS · Rust `cargo test --release` `2 / 2` PASS · Swift 6.4 `SymonKitTests` `9 / 9` PASS
- **Live E2E Commercial Acceptance (`symonstack.service` + `https://symoneural.com`):**
  - Desktop (`1440px`) & mobile (`390px` / `320px`) layout alignment verified (`0px` column drift, `0` horizontal overflow).
  - Authenticated Chat, Code, Reasoning (`Off` / `Moderate` / `High` / `Ultra` `1.5x`), Open MCP grounded execution, `SSD-1B` Image generation (`500` tokens), Sigils render+cutout, `localStorage` persistence, `/suggest` zero-token submission + Admin Inbox triage, and live Stripe Sandbox `$9 / 350,000` Checkout Session creation + retrieval + expiry verified.
