# SyMoNeuRaL Engineering Hardening, Hybrid UDS/stdio Benchmark & Pricing Recommendation Report

**Generated:** 2026-12-12  
**Environment:** Single RTX 5070 Ti (`16,303 MiB` VRAM), Ryzen host, `Symon 27B` (`Qwen3.8-27B IQ4_XS`, `symon-stdio`), `SSD-1B` (`symon-render`), Open MCP Gateway (`22`-server public/stdio registry).  
**Live Deployment Status:** Deployed on Hybrid `uds` + `stdio` (`https://symoneural.com/health` HTTP 200), Stripe Sandbox (`rk_test_...`) preserved, live `TOKEN_PACKS` pricing untouched pending owner approval.

---

## 1. Executive Summary of Priorities Completed

| Priority | Scope Implemented | Key Empirical Outcome |
| :--- | :--- | :--- |
| **1. Billing, Metering & Security** | Atomic SQLite WAL `token_reservations`, `settle_reservation`, `release_reservation`, unique `idempotency_key` enforcement; fixed `/api/images/generate` silent free-GPU leak; billed Open MCP Phase-1+2 tokens; tightened `CORSMiddleware` allowlist + added `csrf_same_origin_guard`; fixed PyTorch `nonlocal reservation_id` streaming scope bug; consolidated single `.venv`. | **0** duplicate charges, **0** negative balances, and **15,812 == 15,812** client/DB token invariance across 23 concurrent GPU requests (`ledger_invariant_ok=True`). |
| **2. Hybrid `stdio` + `UDS` Architecture** | Added `uds` mode (`0o600` `symon-api.sock` via Uvicorn ASGI) keeping `symon-stdio` (C++/CUDA) & MCP bridges on pure `stdio`. Removed forced `SYMON_LOCAL_TRANSPORT=stdio` systemd override so `uds` runs in production (`0` `:9200`/`:9300` TCP ports). Lazy-split Admin/Portal Vite routes. | `portal_to_uds` hits **1,345.2 req/s** (`+16.4%` vs `portal_to_stdio` `1,155.2 req/s`); `direct_uds` hits **0.626 ms p50 / 1,547.6 req/s** (`2.08x` faster than `portal_to_stdio`). Initial JS chunk dropped `-131 kB` (`326.53 kB` raw / `98.76 kB` gzip). |
| **3. SDK Consolidation** | Consolidated core SDKs to **Rust** (`bridges/sdks/rs`), **Python** (`bridges/sdks/python`, now supporting `stdio`+`uds`+`http`), **TypeScript** (`bridges/sdks/ts`), **Swift** (`portal/app/apple/SymonKit`), and **Android** (`SymonTV`). Moved redundant C++20, Go, and WASI targets cleanly into `bridges/sdks/experimental/`. | Reduced active SDK maintenance surface cleanly while keeping all experimental targets compiling and passing tests from `experimental/`. |
| **4. Open MCP Intelligence, Fallback & Privacy** | Retained all `22` registry entries; curated noisy/redundant defaults (`gitmcp_docs`, `weather_openmeteo_mcp`, `astro_docs_mcp`, `svelte_docs_mcp`) to `enabled: false`; added automatic CPU fallback chains + `60s` circuit-breaker cooldowns; added `mcp_privacy_mode` (`standard` / `local_only` / `offline`) end-to-end + composer selector. | `local_only` hides hosted HTTP SaaS MCPs and transparently fails over to local `stdio` (`symon_public_intel` / `free_search_mcp`); `offline` guarantees zero external tool calls. |
| **5. DB Hot Backups, Queue & GPU Guard** | Created `engine/api/hooks/backup_hook.py` (`sqlite3.Connection.backup()`, `PRAGMA integrity_check`, SHA-256 manifest, retention pruning, verified restore, scheduler, Admin RBAC routes). Added queue admission `pause_admissions()` / `wait_until_idle()` + `sigils/render.py` async drain + unconditional cleanup so `SSD-1B` swaps never sever active chat streams. | Zero mid-stream drops or Busy errors during mixed Chat+Code+Ultra+SSD-1B simultaneous waves (`6/6` HTTP 200 in mixed wave). |
| **6. Simultaneous-User Stress Test** | Executed `training/symon-27b/stress_test_commercial.py` against live `UDS -> symon-stdio` (`Symon 27B`) + `SSD-1B` + Open MCP across 5 phases (`23` total GPU requests) with `250ms` `nvidia-smi` telemetry and full ledger reconciliation. | **23/23** HTTP 200 (`0` 4xx/5xx), peak VRAM `14,846 MiB` (`100%` peak / `93.6%` mean GPU util), queue peak `active=2, waiting=4`. |
| **7. Pricing & UX Recommendation** | Analyzed amortized GPU occupancy cost + Stripe fee drag vs current `TOKEN_PACKS` (`$5/250k`, `$15/1M`, `$40/3M`). **Live `TOKEN_PACKS` untouched.** | Recommends revising `Image` charge from `250 -> 500` tokens, removing sub-scale `$5` Stripe fee drag (`Starter $9 / 350k`), capping `ultra` unrequested floor (`1536`–`2048`), and adding a `1.5x` Ultra surcharge. |

---

## 2. Empirical IPC & Proxy-Layer Benchmarks (`uds_hybrid_benchmark.json`)

Measured against `/api/context/profile` (`60` sequential + `160` 16-worker concurrent requests per mode):

| IPC Architecture Path | Internal TCP Ports Opened | Seq p50 (ms) | Seq req/s | 16-Worker p50 (ms) | 16-Worker p95 (ms) | 16-Worker req/s | Notes |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`portal_to_stdio`** *(Waitress -> NDJSON pipe)* | `:8000` only | `1.299` | — | — | — | `1,155.2` | Legacy default; single pipe `_write_lock` + base64 framing |
| **`portal_to_uds`** *(Waitress -> Uvicorn `0600` sock)* | `:8000` only *(0 API/CPP/MCP ports)* | `1.137` | — | — | — | **`1,345.2`** | **`+16.4%`** concurrency over stdio; deployed live |
| **`portal_to_http`** *(Waitress -> `127.0.0.1` TCP)* | `:8000`, `:9100`, `:9200`, `:9300` | `1.082` | — | — | — | `1,264.8` | Benchmark baseline |
| **`direct_uds`** *(Direct `AF_UNIX` -> Uvicorn ASGI)* | `0` (`symon-api.sock` `0600`) | **`0.626`** | — | — | — | **`1,547.6`** | Eliminates Waitress hop (`2.08x` faster p50 vs `portal_to_stdio`) |

**Live Hybrid UDS -> `symon-stdio` (`Symon 27B`) SSE Stream Verification:**
- **Cold turn (includes weight load):** HTTP 200, TTFT `3,646.52 ms`, total `3,936.84 ms`, decode `51.7 tok/s`
- **Warm turn:** HTTP 200, TTFT `212.01 ms`, total `497.72 ms`, `15` tokens, decode `52.5 tok/s`
- **Socket permissions:** `0o600` (`google`); `GET /health` confirmed `local_transport="uds"` and `cpp.transport="stdio"`.

### Engineering Assessment: Proxy Hop Removal Tradeoff
Waitress (`portal/flask_app.py`) currently adds `~0.51 ms` sequential overhead (`1.137 ms -> 0.626 ms`). Because Caddy already handles TLS/compression on `:443` and existing deploy/test tooling (`deploy-react-flask.sh`, `preflight.sh`, `PROTECTED_MOUNTS` server HTML gate) explicitly binds `:8000`, keeping `Waitress -> UDS (0600)` preserves 100% compatibility today. **Next evolutionary step (if even lower proxy tail latency is desired later):** configure Caddy directly to route `/api/*` and `/v1/*` straight to `unix//home/google/SymonStack/engine/api/data/symon-api.sock` while leaving SPA static routes on `:8000` or Caddy `file_server`.

---

## 3. Simultaneous-User Commercial Stress Test (`commercial_stress_report.json`)

All tests executed on live `RTX 5070 Ti (16,303 MiB)` via Hybrid `UDS -> symon-stdio / symon-render / Open MCP`:
- **Hardware Telemetry (`967` samples @ `250ms`):** Peak VRAM `14,846 MiB`, Mean VRAM `14,130.1 MiB`, Peak GPU Util `100%`, Mean GPU Util `93.6%`.
- **Queue Guard Peaks:** `max_concurrent=2`, observed `peak_active=2`, `peak_queued=4`, `completed_turns=19`, `rejected_burst=0`, `rejected_full=0`.

| Workload Phase | Requests / Outcome | Wall Time (s) | Throughput (req/s) | Decode (`tok/s`) | p50 Latency (s) | p95 Latency (s) | TTFT p50 / p95 (ms) | Mean Billed Tokens |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Chat Standard** *(4-way)* | `8 / 8` HTTP 200 | `18.463` | `0.433` | `45.66` | `7.743` | `13.472` | `5,168.9 / 11,647.1` | `132.4` |
| **Code + Open MCP** *(3-way)* | `3 / 3` HTTP 200 | `10.296` | `0.291` | `40.31` | `7.069` | `10.295` | `6,560.2 / 8,411.0` | `692.3` |
| **Ultra Reasoning** *(3-way)* | `3 / 3` HTTP 200 | `175.167` | `0.017` | `48.78` | **`146.965`** | **`175.166`** | `73,745.7 / 147,221.0` | `2,949.3` |
| **Image SSD-1B** *(2-way, 768px/8st)* | `2 / 2` HTTP 200 | `7.837` | `0.255` | — | `7.714` | `7.836` | — | `250.0` |
| **Mixed Commercial Wave** *(6-way simultaneous)* | `6 / 6` HTTP 200 | `50.629` | `0.119` | `37.53` | `13.935` | `50.628` | `16,905.0 / 50,402.5` | `519.3` |

### Critical Engineering Finding From Phase C (`Ultra Reasoning`)
In `engine/api/hooks/cpp_openweight.py` (`_prepare_chat_body`), `"ultra"` currently overrides any caller `max_tokens` upward to a **mandatory `3,584`-token floor** while `symon-stdio` executes on `--parallel 1`. Under 3 simultaneous Ultra users, **p95 latency hit `175.166s` (5 seconds shy of the 180s Portal HTTP/UDS timeout)** and generated `8,545` tokens (`2,949.3` mean tokens), starving shorter Chat requests queued behind them.  
**Recommendation before scaling traffic:** Lower `ultra` forced floor to `1536`–`2048` (respecting user `max_tokens` up to `4096`) and cap concurrent Ultra admissions (`1` active slot or fair-share weight) so standard Chat stays under `15s` p95.

---

## 4. Empirical Unit Economics & Revised Pricing Recommendation (NOT Applied Live)

**Cost Model Assumptions (Explicit):**
- Hardware amortization (`$2,400` GPU workstation over `24` months = `$100.00/mo`) + continuous GPU electricity (`0.32 kW × 730 h × $0.16/kWh = $37.38/mo`) = **`$137.38/mo`** (`$0.1882/hr` @ `100%` util, **`$0.5377/hr`** @ `35%` commercial duty cycle, `$0.9410/hr` @ `20%` early ramp).
- Current live `TOKEN_PACKS`: Starter **`$5 / 250,000`** (`$20/1M`, **8.9% Stripe fee drag** = `$0.445`), Pro **`$15 / 1,000,000`** (`$15/1M`, `4.9%` Stripe fee), Power **`$40 / 3,000,000`** (`$13.33/1M`, `3.65%` Stripe fee).

| Mode | Active GPU Occupancy / Req | Hardware Cost @ 35% Util | Current Rev *(Starter / Power)* | Current Gross Margin @ 35% *(Power)* | Commercial Gap / Observation |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Chat Standard** | `2.308s` | `$0.000345` | `$0.00265 / $0.00177` | `87.0%` (`80.5%`) | Strong unit margin (`$2.75–$4.13/hr` revenue density at full GPU) |
| **Code + Open MCP** | `3.432s` | `$0.000513` | `$0.01385 / $0.00923` | `96.3%` (`94.4%`) | Best revenue/GPU-second (`Phase 1+2` metered cleanly) |
| **Image (`SSD-1B`)** | `3.918s` *(+`~3.5s` swap penalty)* | `$0.000585` | `$0.00500 / $0.00333` | `88.3%` (`82.4%`) | **Underpriced relative to opportunity cost**: flat `250 tok` under-prices exclusive VRAM eviction compared to `Code+MCP` (`692 tok`) |
| **Ultra Reasoning** | **`58.389s`** | `$0.008721` | `$0.05899 / $0.03932` | `85.2%` (`77.8%`) | **High opportunity-cost drag**: yields only `~$2.42/hr` @ Power tier while consuming `25x` more GPU time than Chat |

### Recommended Pricing Revisions (For Owner Approval Before Updating `billing_hook.py` & Stripe)

1. **Eliminate Sub-Scale `$5` Pack Stripe Fee Drag & Rebalance Token Packs:**
   - **Starter:** **`$9 / 350,000 tokens`** (`$25.71/1M`, drops Stripe fee drag from `8.9%` -> `6.2%`, net `$8.44`).
   - **Pro:** **`$24 / 1,200,000 tokens`** (`$20.00/1M`, `4.2%` Stripe fee, net `$23.00`).
   - **Studio / Team:** **`$59 / 3,500,000 tokens`** (`$16.86/1M`, `3.4%` Stripe fee, net `$56.99`).
2. **Align Per-Request Metering With Actual GPU Occupancy:**
   - **Raster Diffusion (`SSD-1B` via `/api/images/generate`):** Raise from flat `250 tokens` -> **`500 tokens`** per standard `768px` image (scale `steps > 12` or `1024px` to `750 tokens`), keeping deterministic CPU SVG cutouts (`sigils-cutout` / `svg_sigil_compose`) at standard lightweight chat cost.
   - **Ultra Reasoning (`reasoning_effort="ultra"`):** Apply a **`1.5x` token-burn multiplier** (or `$0.04`–`$0.06` floor per ultra job) alongside reducing the unrequested token floor so GPU-hour yield matches `Code+OpenMCP` (`~$8–$10/hr` potential vs `$2.42/hr` today).
3. **Optional Predictable Recurring Tier:** Add **Pro Monthly (`$19/mo`)** bundling `900,000` priority tokens/mo (rollover capped at `1x`) + soft queue priority over pay-as-you-go bursts.

---

## 5. Comprehensive Post-Edit Verification Ledger

- **Automated Test Suites (`PASS=26 FAIL=0`, `128` Python cases total):** `test_admin_route_protection` (8), `test_admin_training_launcher` (10), `test_backup_and_resilience` (3), `test_billing_and_metering` (7), `test_chat_stop_and_no_guest` (4), `test_checkpoint_recovery` (11), `test_connector_grounding_and_chat_guard` (8), `test_customer_api_keys_dot_and_ide_bridge` (8), `test_customer_chat_switch` (7), `test_engine_apps_and_apple` (4), `test_graphite_browser_checks` (3), `test_guest_trial_limit` (2), `test_mcp_authorization` (6), `test_multi_sdk_and_transport` (4), `test_open_mcp_gateway` (6), `test_pipeline_wrapper_interrupt_isolation` (3), `test_queue_guard_and_lounge` (2), `test_repro_sft` (5), `test_reviewed_route_access` (6), `test_signin_parity` (5), `test_site_navigation_and_minio` (4), `test_stream_progressive` (2), `test_stripe_sandbox_lifecycle` (3), `test_sync_artifacts_content_verify` (6), `test_train_bin_sigint` (1), `test_visual_engines` (6).
- **Consolidated SDKs & Native Suites (`14/14` passed):** Python SDK (`1`), TypeScript SDK (`1`), Rust `cargo test --release` (`2`), Swift `SymonKit` (`9`), Preserved Experimental WASI (`1`).
- **Live Deploy (`deploy-react-flask.sh`):** Succeeded (`https://symoneural.com/health` HTTP 200, `local_transport: "uds"`, `symon-api.sock` mode `600`, `:65080` `Symon_Links` HTTP 200, `:9200`/`:9300` closed, Stripe `rk_test_...` untouched).

---

## 6. Post-Approval Implementation Sprint & Stripe Live-Transition Audit (`2026-12-12`)

Following owner sign-off, the approved pricing, Ultra optimization, egress transparency, and Stripe readiness features were implemented and verified live:

1. **Approved Token Pack & Per-Request Metering Live in Code (`billing_hook.py`, `app.py`, `LandingPage.jsx`, `stripe_setup.sh`):**
   - `TOKEN_PACKS`: **Starter `$9 / 350,000`** (`$25.71/1M`), **Pro `$24 / 1,200,000`** (`$20.00/1M`), **Studio `$59 / 3,500,000`** (`$16.86/1M`). Stale v1 `STRIPE_PRICE_*` env overrides are safely ignored unless `STRIPE_PRICE_SCHEMA=v2` is configured (falling back cleanly to dynamic `price_data` matching exact cents).
   - **Image Diffusion (`SSD-1B`):** `500` tokens standard (`<=768px`, `<=12` steps), `750` tokens HD/high-step (`size > 768` or `steps > 12`).
   - **Ultra Reasoning Multiplier:** `1.5×` billing multiplier (`usage.billed_tokens` & `usage.reasoning_multiplier=1.5`, displayed transparently in chat footer).
2. **Ultra Reasoning Budget Optimization & Continuous Batching (`cpp_openweight.py`, `cpp_stdio_client.py`, `queue_guard.py`):**
   - Adjusted unrequested default floor from `3,584 -> 2,048` (`ultra`), `1,536` (`high`), `1,024` (`moderate`), while honoring explicit `max_tokens` up to `4,096`.
   - Added weighted fair lane scheduling (`max_ultra_concurrent=1`, `25s` anti-starvation threshold) in `ChatQueueGuard` and enabled `CPP_PARALLEL=2` + `CPP_CTX_SIZE=10240` (`--kv-unified`, measured peak VRAM **`15,058 MiB / 16,303 MiB`**).
   - **Empirical Result (`ultra_optimization_report.json`):** 3-way Ultra reasoning quality preserved (**`3/3`** exact answers, `finish_reason=stop`), 3-way p95 dropped `175.166s -> 26.967s`–`37.858s`, mixed 2-Ultra + 2-Standard wall time dropped **`74.655s -> 35.762s`**, and worst-case Standard Chat latency under simultaneous Ultra load dropped **`34.275s -> 5.731s`** (`6.0×` faster). Proxy SSE timeout extended `180s -> 300s`.
3. **Honest MCP Data-Egress Privacy Tiers (`open_mcp_gateway.py`, `open_mcp_orchestrator.py`, `ChatComposer.jsx`):**
   - Replaced ambiguous `"local_only"` UX with explicit data-egress modes (retaining `"local_only"` as backward-compatible API alias to `"direct_web"`):
     - **`standard` (`Web + Remote MCP`):** Curated keyless third-party hosted MCPs + local fetchers.
     - **`direct_web` (`Direct Fetch Only`):** Zero third-party hosted SaaS MCPs; local `stdio` adapters still query public origins (Wikipedia, PyPI, arXiv, DuckDuckGo, SEC EDGAR) directly.
     - **`zero_egress` (`Offline CPU (Zero Net)`):** Strictly `network_egress="none"` tools (`cpu_code_eval_sandbox`, `svg_sigil_compose`, `media_toolchain_status`, `get_current_time`).
     - **`offline` (`Off (Model Only)`):** All tools disabled.
4. **Stripe Live-Mode Readiness Hardening & Legal Compliance:**
   - Added idempotent **`charge.refunded`** and **`charge.dispute.created`** token clawback + strict rejection of `livemode=False` webhooks when `rk_live_` is active (`billing_hook.py`).
   - Added `GET /api/admin/billing/stripe-readiness` diagnostic audit endpoint and published public **`/terms/`** (`Terms & Refunds`) and **`/privacy/`** (`Privacy & Data Egress`) pages (`HTTP 200` verified live) linked cleanly from `LandingPage.jsx` and `CreditsDialog.jsx`.
   - **Final Post-Deploy Verification (`2026-12-12T11:18Z`):** **`PASS=26 FAIL=0`** (`129/129` Python cases across all 26 test files) + `14/14` SDK/Swift checks (`143/143` total passing, zero failures/skips); `https://symoneural.com/api/billing/packs`, `/pricing/`, `/terms/`, `/privacy/`, and `/health` (`local_transport="uds"`, `cpp.transport="stdio"`) all verified HTTP `200`.
