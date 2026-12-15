# SymonStack Complete File-by-File Verification Tree (`symonstack.md`)

- **Authoritative Branch:** `main` (`origin/main`, base pre-tree SHA `fbbd50d85f72b65a49372bf057ad21d38ae42fc0`; 0 unmerged local or remote branches)
- **Total Tracked First-Party Files:** `1013` (verified 1:1 parity with `tree --gitignore`)
- **Verified (`[x]`):** `1013 / 1013`
- **Blocked (`[!]`):** `0`
- **Remaining (`[ ]`):** `0`
- **Total Real Fixes Applied & Re-Verified:** `187`
- **Upstream Exempt Runtime Verified:** `engine/cpp/src/llama.cpp` (`8b8662c`, built `symon-stdio` live serving Symon 27B in NORMAL mode)
- **Honest Host-OS Boundaries:** iOS SwiftUI/UIKit cross-compiled to ARM64 `.app` via `xtool` + iPhoneOS 27.2 SDK (`idevice_id` 0 devices attached); Android `SymonTV` built & 4/4 JUnit passed (`adb` 0 devices attached); `tests/apps/test_voice.py` 21/33 executed (12 `EngineTests` skipped by design because optional `whisper-cli` + model file are absent on host).

## Slice Progress

| Slice | Total | Proven | Blocked | Status |
| :--- | ---: | ---: | ---: | :--- |
| `S01` | 44 | 44 | 0 | DONE |
| `S02` | 81 | 81 | 0 | DONE |
| `S03` | 134 | 134 | 0 | DONE |
| `S04` | 73 | 73 | 0 | DONE |
| `S05` | 211 | 211 | 0 | DONE |
| `S06` | 82 | 82 | 0 | DONE |
| `S07` | 54 | 54 | 0 | DONE |
| `S08` | 129 | 129 | 0 | DONE |
| `S09` | 75 | 75 | 0 | DONE |
| `S10` | 129 | 129 | 0 | DONE |
| `root-ledger` | 1 | 1 | 0 | DONE (`symonstack.md`) |

## Verified File Tree

```text
.
├── .agents/
│   ├── rules/
│   │   ├── [x] architecture.md — YAML frontmatter validated (trigger=always_on, <24KB budget); 5/5 relative links verified; tests/test_architecture_governance.py 6/6 PASS
│   │   └── [x] git-checkpoints.md — YAML frontmatter validated (trigger=always_on, <24KB budget); tests/test_architecture_governance.py 6/6 PASS
│   └── skills/
│       ├── symoncloud-storage/
│       │   └── [x] SKILL.md — YAML frontmatter validated (name/description/license); referenced scripts/symoncloud_storage.sh verified present; test_architecture_gover...
│       ├── symoneural-architecture/
│       │   └── [x] SKILL.md — YAML frontmatter validated; 19/19 relative links verified; stale training/engines paths fixed; tests/test_architecture_governance.py 6/6 ... [FIXED: 1]
│       └── symoneural-progressive-development/
│           ├── references/
│           │   └── [x] cross-language-examples.md — Structure & 1/1 relative link verified; tests/test_architecture_governance.py 6/6 PASS
│           └── [x] SKILL.md — YAML frontmatter validated; 5/5 relative links verified; tests/test_architecture_governance.py 6/6 PASS
├── bridges/
│   ├── mcp-inputs/
│   │   ├── symon-public-intel/
│   │   │   ├── [x] common.py — py_compile + trace.Trace verified SSRF validation, safe redirect blocker, local HTTP fetch, sanitize_text, html_to_clean_text
│   │   │   ├── [x] providers_code.py — py_compile + trace.Trace executed all 6 adapters (GitHub, SO, PyPI/npm/crates/Go, MDN/Debian/CUDA/PyTorch, NVD/OSV, CPU math/AST/JSON san...
│   │   │   ├── [x] providers_general.py — py_compile + trace.Trace executed wiki/wikidata/wiktionary, archive/openlibrary, feedparser RSS, HTML/JSON/pdftotext PDF extract, Federal... [FIXED: 1]
│   │   │   ├── [x] providers_media.py — py_compile + trace.Trace executed openverse/wikimedia/nasa search, PIL PNG metadata inspect, SVG sigil hex/circle + hex regex guard, ffmp... [FIXED: 1]
│   │   │   ├── [x] providers_science.py — py_compile + trace.Trace executed arXiv(defusedxml)/Crossref/PubMed/OpenAlex, OSM/Open-Meteo/NOAA/USGS, SEC EDGAR & World Bank
│   │   │   └── [x] stdio_server.py — py_compile + trace.Trace verified JSON-RPC initialize/ping/tools/list/tools/call/notifications/errors + stdio main() loop [FIXED: 1]
│   │   ├── symon-trade/
│   │   │   ├── scripts/
│   │   │   │   ├── [x] __init__.py — py_compile + imported under trace.Trace (empty package marker)
│   │   │   │   ├── [x] pin_contract.py — py_compile + trace.Trace executed CLI pin + --diff against mock local OpenAPI YAML into temp file
│   │   │   │   └── [x] verify_contract.py — py_compile + trace.Trace executed CLI verify (exit 0) against mock local OpenAPI YAML & temp contract
│   │   │   ├── symon_trade/
│   │   │   │   ├── auth/
│   │   │   │   │   ├── [x] __init__.py — py_compile + imported & reloaded under trace.Trace
│   │   │   │   │   ├── [x] base.py — py_compile + AuthProvider ABC exercised via KeySigner/OAuth/Bearer subclasses under trace.Trace
│   │   │   │   │   ├── [x] keysigner.py — py_compile + Ed25519/RSA-PSS signing tests + from_file() + logout shred under trace.Trace
│   │   │   │   │   ├── [x] oauth.py — py_compile + KalshiBearerProvider & KalshiOAuthProvider login/refresh/headers/logout under trace.Trace
│   │   │   │   │   └── [x] session.py — py_compile + AuthSession autologin, provider switch, logout shred, status under trace.Trace
│   │   │   │   ├── [x] __init__.py — py_compile + imported & reloaded under trace.Trace
│   │   │   │   ├── [x] config.py — py_compile + Settings.load(), signing_prefix, redacted() under trace.Trace
│   │   │   │   ├── [x] contract.json — Parsed via stdlib json and loaded by symon_trade.handshake.load_contract(); verified schema_version=1, spec_version=3.39.0, 146 endpoints.
│   │   │   │   ├── [x] endpoints.py — py_compile + 5 registry tests + by_name/get/by_key/partitions under trace.Trace
│   │   │   │   ├── [x] formatting.py — py_compile + to_json, cents_to_usd, ts_to_iso, paginate (total & cursor) under trace.Trace
│   │   │   │   ├── [x] handshake.py — py_compile + 4 handshake tests + pin/verify/diff/response_problems/save/load under trace.Trace
│   │   │   │   ├── [x] kalshi_client.py — py_compile + mock REST GET/POST/PUT/DELETE, 429 Retry-After, 404 KalshiAPIError, strict HandshakeDriftError under trace.Trace
│   │   │   │   ├── [x] oauth_app.py — py_compile + fixed port-0 bind order + full loopback PKCE login flow & refresh_access_token against mock server under trace.Trace [FIXED: 1]
│   │   │   │   ├── [x] secrets.py — py_compile + 5 SecureBuffer shred/wipe/repr tests under trace.Trace
│   │   │   │   └── [x] server.py — py_compile + 5 read-only tests + full lifespan & all read/auth/contract/write-blocked tool handlers under trace.Trace
│   │   │   ├── tests/
│   │   │   │   ├── [x] test_handshake.py — py_compile + pytest 4/4 passed under trace.Trace
│   │   │   │   ├── [x] test_readonly.py — py_compile + pytest 5/5 passed under trace.Trace
│   │   │   │   ├── [x] test_registry.py — py_compile + pytest 5/5 passed under trace.Trace
│   │   │   │   ├── [x] test_secrets.py — py_compile + pytest 5/5 passed under trace.Trace
│   │   │   │   └── [x] test_signing.py — py_compile + pytest 5/5 passed under trace.Trace
│   │   │   ├── [x] .env.example — Parsed all KEY=VALUE template lines; verified zero embedded credentials and valid default settings.
│   │   │   ├── [x] .gitignore — Verified ignore patterns protect .env, *.pem, *.key, *.p8, private_key*, *client_secret*, and build caches.
│   │   │   ├── [x] README.md — Parsed markdown structure, verified 0 broken relative links (.env.example) and package script paths exist.
│   │   │   ├── [x] mcp_client.py — py_compile + trace.Trace executed real stdio tool discovery (19 tools) and symon_trade_auth_status call
│   │   │   └── [x] pyproject.toml — Parsed via stdlib tomllib; verified setuptools packages, entrypoints, and pytest config.
│   │   ├── symon-weather/
│   │   │   ├── scripts/
│   │   │   │   └── [x] smoke_mcp.py — py_compile + mcp 2.x/1.x compat fix + handshake (exit 0), missing-creds live (exit 2), fixture live checks under trace.Trace [FIXED: 1]
│   │   │   ├── src/
│   │   │   │   └── symon_weather/
│   │   │   │       ├── [x] __init__.py — py_compile + imported & reloaded under trace.Trace
│   │   │   │       ├── [x] __main__.py — py_compile + executed via stdio `python -m symon_weather` and runpy under trace.Trace
│   │   │   │       ├── [x] server.py — py_compile + mcp 2.x/1.x dual compat fix + 13/13 unittest & direct call_tool under trace.Trace [FIXED: 1]
│   │   │   │       └── [x] xweather.py — py_compile + 10/10 ClientTests + env credential error & redirect blocking under trace.Trace
│   │   │   ├── tests/
│   │   │   │   ├── [x] fixture_server.py — py_compile + sys.path fix + executed as real stdio MCP subprocess & in-process under trace.Trace [FIXED: 1]
│   │   │   │   ├── [x] test_stdio.py — py_compile + mcp 2.x/1.x compat & PYTHONPATH fix + 3/3 async stdio MCP tests passed under trace.Trace [FIXED: 1]
│   │   │   │   └── [x] test_xweather.py — py_compile + 10/10 Xweather client tests passed under trace.Trace
│   │   │   ├── [x] .env.example — Parsed template keys XWEATHER_CLIENT_ID and XWEATHER_CLIENT_SECRET; verified empty placeholder values (zero secrets).
│   │   │   ├── [x] .gitignore — Verified ignore patterns protect .env, *.pem, *.key, secrets/, and build caches.
│   │   │   ├── [x] README.md — Parsed markdown structure, verified 0 broken relative links and scripts/smoke_mcp.py exists.
│   │   │   ├── [x] VERIFICATION.md — Parsed markdown structure and verification checklist; 0 broken links.
│   │   │   └── [x] pyproject.toml — Parsed via stdlib tomllib; verified setuptools src-layout, entrypoint, and mcp>=1.29.0,<3 compatibility. [FIXED: 1]
│   │   ├── [x] README.md — Parsed markdown structure, verified 0 broken relative links and referenced engine/api/hooks/connector_hook.py exists.
│   │   ├── [x] clients.json — Parsed via stdlib json; verified via bridges/mcp-inputs/verify_inputs.py; confirmed local_bridge_dir paths (symon-trade, symon-weather) e...
│   │   └── [x] verify_inputs.py — py_compile + trace.Trace executed verify_inputs.main() validating clients.json read-only invariants
│   ├── mcp-outputs/
│   │   ├── swarms-mcp/
│   │   │   ├── [x] client.py — py_compile + trace.Trace verified SwarmsApiClient auth resolution, start_run/get_run, HTTP/JSON/URL error handling
│   │   │   ├── [x] run_mcp_stdio.sh — Passed `bash -n` and executed end-to-end JSON-RPC initialize, tools/list (2 tools), and ping over stdin/stdout.
│   │   │   └── [x] server.py — py_compile + trace.Trace verified JSON-RPC protocol, tool validation, error isolation, and stdio main() loop
│   │   ├── symon-mcp/
│   │   │   ├── hooks/
│   │   │   │   ├── [x] __init__.py — py_compile + imported & reloaded cleanly under trace.Trace
│   │   │   │   ├── [x] api_hook.py — py_compile + trace.Trace executed HTTP health/chat/teach/memory/telemetry/error + stdio base URL paths
│   │   │   │   ├── [x] cpp_hook.py — py_compile + trace.Trace executed cpp_health over HTTP (up & down) and stdio bridge
│   │   │   │   └── [x] minio_hook.py — py_compile + trace.Trace executed list_minio_artifacts and sync_minio_artifact wrappers with mocked MinIO CLI
│   │   │   ├── [x] PORT — Parsed integer port 9300 via http_server._read_port() and run_mcp_http.sh.
│   │   │   ├── [x] http_server.py — py_compile + trace.Trace verified OPTIONS, GET /health, /mcp/health, /mcp/tools, /mcp/sse, 404, POST /mcp (200/202/400/413) [FIXED: 1]
│   │   │   ├── [x] run_mcp_http.sh — Passed `bash -n` and executed live on ephemeral MCP_PORT serving /mcp/health, /mcp/tools (12 tools), and POST /mcp.
│   │   │   ├── [x] run_mcp_stdio.sh — Passed `bash -n` and executed end-to-end JSON-RPC initialize, tools/list (12 tools), tools/call generate_sigil, -32600, and -32700.
│   │   │   ├── [x] stdio_server.py — py_compile + trace.Trace verified stdin/stdout JSON-RPC main() loop including parse error and notification
│   │   │   └── [x] tools.py — py_compile + trace.Trace verified all 12 tools, read-only push/pull guard, XML-escaped sigil, JSON-RPC non-dict/error handling [FIXED: 1]
│   │   ├── [x] README.md — Parsed markdown structure, verified ../../docs/SWARMS-AGENT-INTEGRATION.md and all 3 referenced repo paths exist.
│   │   ├── [x] run_server.sh — Passed `bash -n` and executed live on ephemeral MCP_PORT verifying delegation to symon-mcp/run_mcp_http.sh and HTTP /mcp/health, /mcp/too...
│   │   ├── [x] servers.json — Parsed via stdlib json; verified via bridges/mcp-outputs/verify_outputs.py; confirmed runtime_dir paths (symon-mcp, swarms-mcp) exist.
│   │   └── [x] verify_outputs.py — py_compile + trace.Trace executed verify_outputs.main() verifying symon-mcp (12 tools) and symon-swarms-mcp (2 tools)
│   ├── sdks/
│   │   ├── python/
│   │   │   ├── [x] symon_sdk.py — py_compile + trace.Trace verified stdio/http switching, health, context_profile, mcp_tools, mcp_call, SSE chat_stream, error handling
│   │   │   └── [x] test_python_sdk.py — py_compile + unittest passed (1/1) under trace.Trace
│   │   ├── rs/
│   │   │   ├── src/
│   │   │   │   ├── [x] lib.rs — Compiled cleanly (`cargo check --all-targets`, 0 warnings), passed `cargo test` (2/2), and executed HTTP, chunked-encoding, stdio ASGI, a...
│   │   │   │   └── [x] main.rs — Compiled cleanly (`cargo build`) and executed `symon-rs` across `--transport http` (normal + chunked + `--bench 3`) and `--transport stdi...
│   │   │   ├── tests/
│   │   │   │   └── [x] sdk_tests.rs — Compiled & passed 2/2 integration tests (`test_base64_roundtrip`, `test_ndjson_field_extraction_and_transport_switch`) via `cargo test`.
│   │   │   ├── [x] Cargo.lock — Parsed via stdlib tomllib and validated by `cargo check --all-targets` & `cargo test` (Cargo 1.98.1).
│   │   │   └── [x] Cargo.toml — Parsed via stdlib tomllib; validated by `cargo check --all-targets`, `cargo build`, and `cargo test` (zero warnings, edition 2024).
│   │   ├── swift/
│   │   │   ├── Sources/
│   │   │   │   └── symon-swift/
│   │   │   │       └── [x] main.swift — Compiled with Swift 6.4 and executed `symon-swift` binary across HTTP (single + `--bench 3`), stdio (`/api/context/profile` single + `--b...
│   │   │   └── [x] Package.swift — Parsed and built cleanly with Swift 6.4 (`swift build --scratch-path /tmp/audit-s06-swift-build`, linking local SymonKit).
│   │   ├── ts/
│   │   │   ├── src/
│   │   │   │   ├── [x] cli.ts — Executed natively on Node v24.19.0 (V8 coverage 71/76 lines) across `--transport stdio` (single + `--bench 2`) and `--transport http` (si...
│   │   │   │   └── [x] symonClient.ts — Executed natively on Node v24.19.0 (V8 coverage 315/490 lines): passed `node --test tests/sdk.test.ts` (stdio profile + MCP) plus HTTP he...
│   │   │   ├── tests/
│   │   │   │   └── [x] sdk.test.ts — Executed natively on Node v24.19.0 (`node --test tests/sdk.test.ts`, V8 coverage 21/21 lines): 1/1 test passed.
│   │   │   └── [x] tsconfig.json — Parsed via stdlib json; verified strict NodeNext + allowImportingTsExtensions config matching src/**/*.ts and tests/**/*.ts.
│   │   └── [x] README.md — Parsed markdown structure, verified 0 broken relative links and all 9 referenced repo/SDK/benchmark paths exist.
│   └── [x] README.md — Parsed markdown structure, verified 0 broken relative links and all 8 referenced repo paths exist.
├── docs/
│   ├── archive/
│   │   └── [x] WORKLOG-2026-12-12.md — Markdown structure valid (balanced fences, 7 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── learning/
│   │   └── [x] README.md — Markdown structure valid (balanced fences, 1 headings, 1 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── mining/
│   │   ├── [x] ASIC-HARDWARE-REGISTRY.json — json.loads OK; 6 ASIC miner hardware profiles verified, 0 secrets
│   │   ├── [x] DEVELOPER-FEE-PROPOSAL.md — Markdown structure valid (balanced fences, 4 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   ├── [x] FIRMWARE-BUILD-REGISTRY.json — json.loads OK; 9 firmware artifacts + SHA-256 digests verified (physical_hardware_verified=false honest gate), 0 secrets
│   │   ├── [x] FIRMWARE-DEVELOPMENT-QUEUE.md — Markdown structure valid (balanced fences, 1 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   ├── [x] HARDWARE-COMPATIBILITY-MATRIX.md — Markdown structure valid (balanced fences, 1 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   ├── [x] LICENSING-AND-COMPLIANCE.md — Markdown structure valid (balanced fences, 3 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   ├── [x] MINING-MARKET-INTELLIGENCE.md — Markdown structure valid (balanced fences, 3 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   ├── [x] PROFITABILITY-AND-REVENUE-MODELS.md — Markdown structure valid (balanced fences, 4 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   ├── [x] SCHEDULER-STATUS.md — Markdown structure valid (balanced fences, 2 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   │   └── [x] SYMON-MINING-OS-ARCHITECTURE.md — Markdown structure valid (balanced fences, 4 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── ravencalc/
│   │   └── [x] README.md — Markdown structure valid (balanced fences, 3 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── training/
│   │   └── [x] README.md — Markdown structure valid (balanced fences, 1 headings, 2 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] AGENT-REGISTRY.md — Markdown structure valid (balanced fences, 1 headings, 24 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] APP-FACTORY-CATALOG.json — json.loads OK; 9 cataloged iOS apps verified, 9/9 folder_name dirs exist in portal/app/apple/, 0 secrets
│   ├── [x] APP-FACTORY-DASHBOARD.md — Markdown structure valid (balanced fences, 3 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] APP-MARKET-INTELLIGENCE.md — Markdown structure valid (balanced fences, 5 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] APP-PORTFOLIO-ROADMAP.md — Markdown structure valid (balanced fences, 3 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] APPLE-DISTRIBUTION-GUIDE.md — Markdown structure valid (balanced fences, 9 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 2]
│   ├── [x] APPLICATION-FACTORY-ARCHITECTURE.md — Markdown structure valid (balanced fences, 4 headings, 4 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] ARCHITECTURAL-COVERAGE-REGISTER.md — Markdown structure valid (balanced fences, 16 headings, 79 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] ARCHITECTURE.md — Markdown structure valid (balanced fences, 5 headings, 16 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] CAPABILITY-REGISTRY.json — json.loads OK; 115 capabilities pass build_platform_catalog.py --check & engineering_preflight.py, 0 secrets
│   ├── [x] COMMERCIAL-ARCHITECTURE-AND-PRICING-REPORT.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] ENGINEERING-PLATFORM-ROADMAP.md — Markdown structure valid (balanced fences, 4 headings, 13 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] ENGINEERING-PREFLIGHT.md — Markdown structure valid (balanced fences, 1 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] EXECUTIVE-DASHBOARD.md — Markdown structure valid (balanced fences, 6 headings, 2 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] HOST-SECURITY-AUDIT-2026-12-12.md — Markdown structure valid (balanced fences, 5 headings, 1 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] LINUX-DISTRIBUTION-ROADMAP.md — Markdown structure valid (balanced fences, 4 headings, 2 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] LOCAL-AI-DECISION.md — Markdown structure valid (balanced fences, 4 headings, 3 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] MINIO-RECOVERY-MANIFEST.json — json.loads OK; historical MinIO recovery manifest preserved (55 stranded + 23 local weight SHA-256 records), 0 secrets
│   ├── [x] MINIO-RECOVERY-PROCEDURE.md — Markdown structure valid (balanced fences, 5 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] MINIO-RECOVERY-RECEIPT.md — Markdown structure valid (balanced fences, 3 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] MOBILE-DISTRIBUTION-ROADMAP.md — Markdown structure valid (balanced fences, 8 headings, 1 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] MODEL-ENGINEERING-ROADMAP.md — Markdown structure valid (balanced fences, 5 headings, 1 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] OPEN-MCP-REGISTRY.md — Markdown structure valid (balanced fences, 4 headings, 3 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] PRODUCTION-BASELINES-SYMON-27B.md — Markdown structure valid (balanced fences, 4 headings, 3 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] README.md — Markdown structure valid (balanced fences, 6 headings, 28 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 2]
│   ├── [x] SECURITY-AND-PERMISSIONS.md — Markdown structure valid (balanced fences, 4 headings, 4 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] SKILL-REGISTRY.md — Markdown structure valid (balanced fences, 1 headings, 25 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] STDIO-VS-HTTP-BENCHMARK.md — Markdown structure valid (balanced fences, 7 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] SWARMS-AGENT-INTEGRATION.md — Markdown structure valid (balanced fences, 12 headings, 1 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] SYMON-PORTAL-CONTRACTS.md — Markdown structure valid (balanced fences, 5 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] TOOL-AUTHORIZATION-CHECKLIST.md — Markdown structure valid (balanced fences, 8 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] mcp-architecture.md — Markdown structure valid (balanced fences, 7 headings, 1 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] symon-0.5b-nano.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-12b-vision.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-14b-coder.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-14b-core.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-14b-think.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-21b-a3.6b-pro.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-27b.md — Markdown structure valid (balanced fences, 4 headings, 2 local links & anchors verified, 0 broken refs, 0 secrets)
│   ├── [x] symon-2b-bit.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-322m-instruct.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-7b-omni.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-8b-flow.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-compare.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-describe.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-generate.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-inspect.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-read.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-repair.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-restore.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-restyle.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   ├── [x] symon-sticker.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
│   └── [x] symon-upscale.md — Markdown structure valid (balanced fences, 10 headings, 0 local links & anchors verified, 0 broken refs, 0 secrets) [FIXED: 1]
├── engine/
│   ├── api/
│   │   ├── hooks/
│   │   │   ├── [x] __init__.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] app_hosts.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] auth_crypto.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] auth_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] auth_schema.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] backup_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] billing_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] chat_guard.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] connector_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] context_json.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] cpp_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] cpp_openweight.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] cpp_stdio_client.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] dot_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] feedback_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] gpu_changer.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] ide_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] mcp_stdio_client.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] minio_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] model_hook.py — py_compile + real tiny CPU ModernTransformerLM checkpoint load/generate/stream/BF16 AdamW live_micro_update/unload + PyTorch /v1/chat/com... [FIXED: 1]
│   │   │   ├── [x] open_mcp_catalog.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] open_mcp_gateway.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] open_mcp_orchestrator.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] open_mcp_security.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] open_mcp_selection.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] queue_guard.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] stripe_adapter.py — py_compile + test_stripe_sandbox_lifecycle + test_billing_and_metering + isolated mocked-HTTP tests for env load, HMAC verification, pric...
│   │   │   ├── [x] swarms_runner.py — py_compile + SwarmsConfigAndRunnerTests (4/4 in swarms venv w/ real swarms SDK) + canonical routes/swarms.py TestClient execution. Trace:...
│   │   │   ├── [x] swarms_store.py — py_compile + SwarmsPostgresMigrationIntegrationTests (real Postgres DDL + CRUD lifecycle) + SwarmsConfigAndRunnerTests + canonical routes...
│   │   │   ├── [x] teach_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] telemetry_hook.py — py_compile + test_storage_overview + gpu/host/advisories/ports/storage_overview execution + no-torch fallback verification in swarms venv... [FIXED: 1]
│   │   │   ├── [x] training_catalog.py — py_compile + parse_training_metrics (step/ladder/eval/sample/stage) + verified 100% of catalog scripts/cwds exist on disk. Trace: 401 lin... [FIXED: 2]
│   │   │   ├── [x] training_discovery.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] training_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] training_preflight.py — py_compile + test_admin_training_launcher + synthetic isolated TRAINING_ROOT preflight_sft_chat_7h (ready + gpu_busy) & preflight_pipelin... [FIXED: 1]
│   │   │   ├── [x] transport_switch.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   └── [x] user_memory_hook.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   ├── inputs/
│   │   │   ├── [x] README.md — Verified markdown structure, 6/6 client IDs matching engine/api/inputs/clients.json, and existing referenced paths (bridges/mcp-inputs/). [FIXED: 1]
│   │   │   ├── [x] __init__.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] base.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] clients.json — Parsed with json.loads (schema=1, 6 clients: anthropic_api, openai_api, kalshi_api, weather_api, xweather_api, huggingface_api) and loade...
│   │   │   └── [x] registry.py — py_compile + test_admin_training_launcher + local mock HTTP server tests for Anthropic, OpenAI, Kalshi, Weather, HuggingFace (dataset_inf... [FIXED: 1]
│   │   ├── migrations/
│   │   │   └── [x] 001_create_swarms_runs.sql — Validated DDL syntax and executed idempotently against real PostgreSQL via tests.test_swarms_agent_integration.SwarmsPostgresMigrationInt...
│   │   ├── outputs/
│   │   │   ├── [x] README.md — Verified markdown structure and referenced paths (engine/api/app.py, engine/api/inputs/, engine/api/outputs/, bridges/mcp-outputs/symon-m...
│   │   │   ├── [x] __init__.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] catalog.json — Parsed with json.loads (port=9100, 5 groups, 24 endpoints) and verified 24/24 endpoints exist in live engine.api.app OpenAPI schema (150 ...
│   │   │   └── [x] registry.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   ├── routes/
│   │   │   ├── [x] __init__.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] app_gateway.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] app_portal.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] apps.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] auth_and_access.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] billing_and_feedback.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] chat_and_media.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] chat_backends.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] chat_helpers.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] chat_media_bridge.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] dot_and_ide.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] live.py — py_compile + TestClient execution covering disabled/enabled /state, /now (200/404/503), /vods, /usage, /hls/{name} (.m3u8, .ts, 404, 503)...
│   │   │   ├── [x] mcp_and_inputs.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] mining.py — py_compile + test_mining_systems + TestClient GET /api/mining/status (200). Trace: 9 lines executed (8/9 executable = 88.9%).
│   │   │   ├── [x] ravencalc.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] sigils.py — py_compile + TestClient execution covering /packs, /state, /render (400/503/500/200 + PROMPT_GATE), /from-image (cutout + redraw), /from-...
│   │   │   ├── [x] streamer.py — py_compile + TestClient execution covering /state, /playlist (pasted + URL/BlockedURL/FetchError), /xtream/info+channels, /epg, /epg/xmlt...
│   │   │   ├── [x] streamer_guide.py — py_compile + TestClient execution covering /state, /catalogue (400/200), /filter (400/200 + apply=True + _relax fallback). Trace: 95 line...
│   │   │   ├── [x] swarms.py — py_compile + canonical TestClient verification (401 auth, 202 queued, 200 wait, per-user 404 isolation, admin read, sanitized 503 for mis...
│   │   │   ├── [x] system_and_models.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   ├── [x] training_and_ops.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   │   └── [x] voice.py — py_compile + TestClient execution covering /state (off/on), /transcribe (503/401/400/200 across raw, JSON base64, multipart/form-data, As...
│   │   ├── [x] PORT — Parsed engine/api/PORT -> valid TCP port 9100; verified parity with engine/api/outputs/catalog.json and run_api.sh.
│   │   ├── [x] __init__.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   ├── [x] app.py — py_compile + OpenAPI generation (150 paths / 161 ops) + 128 unittest tests + targeted FastAPI TestClient & _eject_disc unload_checkpoint ... [FIXED: 1]
│   │   ├── [x] dependencies.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   ├── [x] requirements.txt — Parsed all 6 PEP 508 entries via packaging.requirements.Requirement (fastapi, uvicorn[standard], pydantic, tiktoken, psycopg[binary], swa...
│   │   ├── [x] run_api.sh — bash -n PASSED; executed in isolated temp mirror with mock .venv/bin/python verifying PORT=9100, PYTHONPATH resolution, and `python -m en...
│   │   ├── [x] schemas.py — py_compile + multi-threaded trace.Trace across 133 isolated unittest tests (0 failures) + targeted S02 FastAPI/hook verification harness ...
│   │   ├── [x] set_password.py — py_compile + direct CLI execution under trace.Trace (--list, --invite, interactive short/mismatch/success password prompts, unknown email...
│   │   ├── [x] set_password.sh — bash -n PASSED; executed directly against isolated temp SYMON_AUTH_DB with --list and --invite gmcdonald@symoneural.com (exit 0).
│   │   ├── [x] stdio_server.py — py_compile + isolated subprocess execution under trace.Trace over real stdin/stdout NDJSON pipes (ready handshake, bad-JSON error, GET /h...
│   │   ├── [x] stripe_setup.sh — bash -n PASSED; executed --sandbox with isolated temp HOME and mocked stripe CLI; verified chmod 600 stripe.env generation with v2 price ...
│   │   └── [x] webhook_edge.py — py_compile + real ephemeral localhost ThreadingHTTPServer HTTP/1.1 test (GET /health 200, GET /api/auth/me 403, POST /v1/chat/completions... [FIXED: 1]
│   ├── app/
│   │   ├── live/
│   │   │   ├── [x] README.md — UTF-8 Markdown verified (250 lines, 13 headings, 0 relative file links resolved cleanly)
│   │   │   ├── [x] SMOKE.md — UTF-8 Markdown verified (95 lines, 6 headings, 0 relative file links resolved cleanly)
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via tests/apps/test_live.py & apps_status() (trace.Trace executed 34/97 raw lines)
│   │   │   ├── [x] hls.py — py_compile + trace.Trace via tests/apps/test_live.py (HLS segment/manifest parsing & stale checks) (trace.Trace executed 110/270 raw lines)
│   │   │   ├── [x] obs.py — py_compile + trace.Trace via tests/apps/test_live.py + live ephemeral asyncio WebSocket mock OBS v5 handshake/probes/polling/events/stop ...
│   │   │   ├── [x] symoneural-live.env.example — Parsed 5 KEY=VALUE env template entries cleanly
│   │   │   └── [x] verify_bridge.py — py_compile + trace.Trace executing main() against ephemeral local WebSocket mock OBS v5 server with temp config.json + missing config che...
│   │   ├── mining/
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via tests/test_mining_systems.py & mining/fleet verification (trace.Trace executed 8/49 raw lines)
│   │   │   ├── [x] adapters.py — py_compile + trace.Trace via tests/test_mining_systems.py (SSRF host validation & live mock socket protocol clients) (trace.Trace execute...
│   │   │   ├── [x] devfee.py — py_compile + trace.Trace via tests/test_mining_systems.py (triple-gated devfee policy & net gain waiver) (trace.Trace executed 55/88 raw ...
│   │   │   ├── [x] fleet.py — py_compile + trace.Trace executing list_fleet/upsert_miner/probe_existing_miner/remove_miner/admin_overview against isolated temp SQLite ...
│   │   │   └── [x] profitability.py — py_compile + trace.Trace via tests/test_mining_systems.py + benchmark_profiles_summary() (trace.Trace executed 112/167 raw lines)
│   │   ├── ravencalc/
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via tests/apps/test_ravencalc.py & tests/test_ravencalc_integration.py (trace.Trace executed 14/31 raw lines)
│   │   │   ├── [x] plotter.py — py_compile + trace.Trace via tests/test_ravencalc_integration.py + direct run_plot() multi-curve, derivative, asymptote, Eq, constant, an...
│   │   │   ├── [x] ravencalc.py — py_compile + trace.Trace via tests/apps/test_ravencalc.py & tests/test_engine_apps_and_apple.py (trace.Trace executed 357/801 raw lines)
│   │   │   ├── [x] steps.py — py_compile + trace.Trace via tests/apps/test_ravencalc_steps.py (trace.Trace executed 92/181 raw lines)
│   │   │   └── [x] symbolic.py — py_compile + trace.Trace via tests/apps/test_ravencalc*.py & plotter tests (trace.Trace executed 58/103 raw lines)
│   │   ├── remix/
│   │   │   ├── data/
│   │   │   │   └── taste/
│   │   │   │       └── [x] sft.jsonl — Parsed all 200 JSONL records cleanly (schema keys=['_provenance', 'messages'])
│   │   │   ├── deploy/
│   │   │   │   └── [x] setup.sh — bash -n PASS; executed --help (rc=0) and --check read-only inspection (reached Result step cleanly)
│   │   │   ├── docs/
│   │   │   │   ├── [x] DEPLOY.md — UTF-8 Markdown verified (92 lines, 5 headings, 0 relative file links resolved cleanly)
│   │   │   │   ├── [x] LICENSING.md — UTF-8 Markdown verified (142 lines, 14 headings, 0 relative file links resolved cleanly)
│   │   │   │   └── [x] PRODUCTION-READINESS.md — UTF-8 Markdown verified (87 lines, 8 headings, 0 relative file links resolved cleanly)
│   │   │   ├── static/
│   │   │   │   └── [x] index.html — HTMLParser validated 5 DOM IDs + Node Function() JS syntax PASS; Playwright unavailable (ModuleNotFoundError), verified via HTMLParser + ...
│   │   │   ├── symoneural_dj/
│   │   │   │   ├── connectors/
│   │   │   │   │   ├── [x] __init__.py — py_compile + trace.Trace via pytest engine/app/remix/tests/test_connectors.py (11/11 PASS) (trace.Trace executed 29/66 raw lines)
│   │   │   │   │   ├── [x] base.py — py_compile + trace.Trace via Connector protocol checks in test_connectors.py & live mock HTTP runs (trace.Trace executed 39/129 raw lines)
│   │   │   │   │   ├── [x] spotify.py — py_compile + trace.Trace executing OwnershipStore, TokenStore, OAuth/refresh/search/create_playlist/add_tracks/upload_cover/taste_summary... [FIXED: 2]
│   │   │   │   │   └── [x] ytmusic.py — py_compile + trace.Trace executing YouTubeMusicClient OAuth/search/create_playlist/add_tracks/upload_cover/taste_summary against local mo...
│   │   │   │   ├── [x] __init__.py — py_compile + trace.Trace via remix test suite & direct package import (trace.Trace executed 2/5 raw lines)
│   │   │   │   ├── [x] app.py — py_compile + trace.Trace via pytest engine/app/remix/tests/test_routes.py (10/10 PASS) + standalone SQLite auth/meter & TestClient (trace... [FIXED: 2]
│   │   │   │   ├── [x] config.py — py_compile + trace.Trace via load_settings() & remix pytest suite (trace.Trace executed 41/56 raw lines)
│   │   │   │   ├── [x] cover.py — py_compile + trace.Trace rendering 25 distinct 640x640 JPEG covers (<256 KiB, valid JPEG header, 0 failures after fix) + remix routes (tr... [FIXED: 1]
│   │   │   │   ├── [x] httpclient.py — py_compile + trace.Trace exercising BOTH httpx mode (pytest suite) AND stdlib urllib fallback GET/POST/PUT against local ephemeral HTTP s... [FIXED: 1]
│   │   │   │   ├── [x] jobs.py — py_compile + trace.Trace via JobStore + JobJournal append/0600/lookup/recent + test_routes.py full job flow (trace.Trace executed 106/165...
│   │   │   │   ├── [x] main.py — py_compile + trace.Trace importing/reloading symoneural_dj.main with temp env paths (app initialized cleanly) (trace.Trace executed 3/4 r...
│   │   │   │   ├── [x] matching.py — py_compile + trace.Trace via pytest test_matching.py (7/7 PASS) + Track dataclass matching (trace.Trace executed 38/62 raw lines) [FIXED: 1]
│   │   │   │   ├── [x] pipeline.py — py_compile + trace.Trace executing run_job() end-to-end with BOTH FakeSpotify (test_routes.py) and real SpotifyClient+SymonClient against... [FIXED: 1]
│   │   │   │   ├── [x] spotify.py — py_compile + trace.Trace verifying compatibility re-exports (OwnershipStore, SpotifyAuthError, SpotifyClient, TokenStore) (trace.Trace ex...
│   │   │   │   └── [x] symon_client.py — py_compile + trace.Trace via test_connectors.py parse_tracklist tests + SymonClient.generate/generate_playlist against local mock server ... [FIXED: 1]
│   │   │   ├── tests/
│   │   │   │   ├── [x] conftest.py — py_compile + trace.Trace via pytest engine/app/remix/tests/ (28/28 PASS) (trace.Trace executed 68/158 raw lines)
│   │   │   │   ├── [x] test_connectors.py — py_compile + trace.Trace via pytest (11/11 PASS) (trace.Trace executed 48/97 raw lines)
│   │   │   │   ├── [x] test_matching.py — py_compile + trace.Trace via pytest (7/7 PASS) (trace.Trace executed 29/46 raw lines)
│   │   │   │   └── [x] test_routes.py — py_compile + trace.Trace via pytest (10/10 PASS after fixing app.py missing sibling dependency) (trace.Trace executed 79/123 raw lines)
│   │   │   ├── [x] README.md — UTF-8 Markdown verified (145 lines, 13 headings, 0 relative file links resolved cleanly)
│   │   │   ├── [x] THIRD-PARTY-LICENSES.md — UTF-8 Markdown verified (106 lines, 9 headings, 0 relative file links resolved cleanly)
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via engine/app/remix/routes + apps_status() (trace.Trace executed 4/6 raw lines)
│   │   │   ├── [x] catalog-info.yaml — yaml.safe_load PASS; kind=Component, name=symoneural-remix
│   │   │   ├── [x] pyproject.toml — tomllib.loads PASS; project=symoneural-dj v0.1.0 (5 deps)
│   │   │   ├── [x] requirements.txt — Parsed 5 requirement specifications cleanly
│   │   │   ├── [x] routes.py — py_compile + trace.Trace via tests/test_engine_apps_and_apple.py + direct SYMON_REMIX_ENABLED=0/1 parse-tracklist & health/state checks (...
│   │   │   └── [x] run.sh — bash -n PASS; executed foreground & --daemon branches in temp dir with mocked PY stub (rc=0, dj.pid written)
│   │   ├── sigils/
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via tests/apps/test_sigils.py & apps_status() (trace.Trace executed 27/131 raw lines)
│   │   │   ├── [x] cutout_worker.py — py_compile + trace.Trace executing main() for missing-args (rc=2), forbidden CC-BY-NC model gate (rc=2), and u2net cutout with synthetic ...
│   │   │   ├── [x] listen.py — py_compile + trace.Trace via tests/apps/test_sigils.py + real ffmpeg WAV decode & mock whisper-cli transcribe/error paths (trace.Trace ex...
│   │   │   ├── [x] matte.py — py_compile + trace.Trace via tests/apps/test_sigils.py & sigils/pipeline chroma keying (trace.Trace executed 182/361 raw lines)
│   │   │   ├── [x] pipeline.py — py_compile + trace.Trace executing decode_b64 (data URL + error), encode_png, matte_and_write, finish_chroma, write_segmented in temp dir...
│   │   │   ├── [x] png.py — py_compile + trace.Trace via tests/apps/test_sigils.py & sigils/upload/pipeline PNG round-trips (trace.Trace executed 133/226 raw lines)
│   │   │   ├── [x] render.py — py_compile + trace.Trace via tests/apps/test_sigils.py + build_argv (img2img) & run() with mock governor/engine/gpu hooks in temp dir (tr...
│   │   │   ├── [x] segment.py — py_compile + trace.Trace via tests/apps/test_sigils.py + cut_file() with mock cutout worker & temp onnx weights (trace.Trace executed 41/...
│   │   │   └── [x] upload.py — py_compile + trace.Trace executing real ffmpeg normalise/prepare (square=True & square=False) + oversized/bad-image Undecodable branches ...
│   │   ├── streamer/
│   │   │   ├── guide/
│   │   │   │   ├── [x] README.md — UTF-8 Markdown verified (396 lines, 21 headings, 0 relative file links resolved cleanly)
│   │   │   │   └── [x] __init__.py — py_compile + trace.Trace via tests/apps/test_guide.py (trace.Trace executed 379/941 raw lines)
│   │   │   ├── [x] README.md — UTF-8 Markdown verified (463 lines, 16 headings, 0 relative file links resolved cleanly)
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via tests/apps/test_streamer.py & apps_status() (trace.Trace executed 26/79 raw lines)
│   │   │   ├── [x] codecs.py — py_compile + trace.Trace via tests/apps/test_streamer.py (trace.Trace executed 81/157 raw lines)
│   │   │   ├── [x] epg.py — py_compile + trace.Trace via tests/apps/test_epg.py (trace.Trace executed 184/382 raw lines)
│   │   │   ├── [x] hls_crypto.py — py_compile + trace.Trace via tests/apps/test_streamer.py (trace.Trace executed 30/81 raw lines)
│   │   │   ├── [x] m3u.py — py_compile + trace.Trace via tests/apps/test_streamer.py (trace.Trace executed 178/348 raw lines)
│   │   │   ├── [x] safefetch.py — py_compile + trace.Trace via tests/apps/test_streamer.py & test_epg.py (trace.Trace executed 272/707 raw lines)
│   │   │   ├── [x] sessions.py — py_compile + trace.Trace via tests/apps/test_streamer.py (trace.Trace executed 215/970 raw lines)
│   │   │   └── [x] xtream.py — py_compile + trace.Trace via tests/apps/test_streamer.py & test_epg.py (trace.Trace executed 108/282 raw lines)
│   │   ├── voice/
│   │   │   ├── [x] README.md — UTF-8 Markdown verified (70 lines, 5 headings, 0 relative file links resolved cleanly)
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace via tests/apps/test_voice.py & apps_status() (trace.Trace executed 28/135 raw lines)
│   │   │   ├── [x] asr.py — py_compile + trace.Trace via tests/apps/test_voice.py + real ffmpeg transcode/probe_wav + mock whisper-cli success/empty-stdout-trap/erro...
│   │   │   └── [x] tts.py — py_compile + trace.Trace via tests/apps/test_voice.py + fake executable piper probe check (trace.Trace executed 33/103 raw lines)
│   │   ├── [x] __init__.py — py_compile + trace.Trace via apps_status(), tests/test_engine_apps_and_apple.py, tests/test_mining_systems.py (trace.Trace executed 23/50...
│   │   ├── [x] browser_pool.py — py_compile + trace.Trace via tests/test_browser_gateway.py + direct read_pool() valid loopback/private HTTPS & all 10 validation error br...
│   │   ├── [x] first_party_registry.py — py_compile + trace.Trace via tests/test_ravencalc_integration.py + direct compute/plot/intent/offline/error/evidence execution (trace.Tra...
│   │   └── [x] shared_theme.py — py_compile + trace.Trace via render_shared_theme_css() & tests/test_engine_apps_and_apple.py (trace.Trace executed 72/90 raw lines)
│   ├── cpp/
│   │   ├── [x] PORT — Parsed valid TCP port integer: 9200
│   │   ├── [x] README.md — UTF-8 Markdown verified (25 lines, 3 headings, 0 relative file links resolved cleanly)
│   │   ├── [x] apply_symon_arch.py — py_compile + trace.Trace patching 8/8 files in isolated mock llama.cpp tree + idempotency 2nd pass + CLI valid/missing-dir checks (trace....
│   │   ├── [x] build_llama_server.sh — bash -n PASS; executed full configure/patch/build flow in temp dir with mocked cmake/ninja stubs (rc=0, port 9200)
│   │   ├── [x] build_symon_stdio.sh — bash -n PASS; executed end-to-end with mocked g++ in temp dir (rc=0) + verified real g++ compile flags against live llama.cpp headers/lib...
│   │   ├── [x] run_llama_server.sh — bash -n PASS; executed CPU (ngl=0, --no-kv-offload), GPU arg-build (cache_ram=8192), and missing-model (rc=2) branches with LLAMA_SERVER_...
│   │   └── [x] symon_stdio.cpp — g++ -O2 -std=c++17 compiled & linked against llama.cpp libs into temp dir; executed invalid-arg & missing-GGUF protocol paths emitting va...
│   ├── learning/
│   │   ├── modalities/
│   │   │   ├── [x] README.md — UTF-8 Markdown verified (18 lines, 2 headings, 4 relative file links resolved cleanly)
│   │   │   ├── [x] __init__.py — py_compile + trace.Trace package import & exports (trace.Trace executed 5/12 raw lines)
│   │   │   ├── [x] telemetry.py — py_compile + trace.Trace executing collect_device_telemetry() & format_telemetry_context() (trace.Trace executed 75/117 raw lines)
│   │   │   ├── [x] vision.py — py_compile + trace.Trace executing VisionAdapter capabilities(), observe_image() on synthetic PNG, and FileNotFoundError path (trace.Trac...
│   │   │   └── [x] voice.py — py_compile + trace.Trace executing VoiceAdapter capabilities(), _piper_sample_rate(), missing-file transcribe(), empty speak() (trace.Tra...
│   │   ├── [x] README.md — UTF-8 Markdown verified (8 lines, 1 headings, 3 relative file links resolved cleanly)
│   │   ├── [x] __init__.py — py_compile + trace.Trace package import & exports (trace.Trace executed 5/19 raw lines)
│   │   ├── [x] capacity_monitor.py — py_compile + trace.Trace executing SysadminCapacityMonitor below-threshold, milestone JSONL advisory write, and dedupe in temp dir (trace...
│   │   └── [x] live_teach.py — py_compile + trace.Trace executing full main() CPU interactive loop (/telemetry, /admin, teach:, reinforce, empty teach:, save, quit) on ... [FIXED: 1]
│   ├── storage/
│   │   ├── [x] PORT — Parsed valid TCP port integer: 9000
│   │   └── [x] README.md — UTF-8 Markdown verified (43 lines, 4 headings, 2 relative file links resolved cleanly)
│   └── training/
│       ├── bitnet_158/
│       │   ├── [x] README.md — UTF-8 Markdown verified (7 lines, 1 headings, 0 relative file links resolved cleanly)
│       │   ├── [x] bitnet_model.py — py_compile + trace.Trace running CPU BitNetLM check + 2-step smoke train & checkpoint save in temp dir (trace.Trace executed 161/211 raw ...
│       │   └── [x] engine.json — json.loads PASS; id='bitnet_158', entrypoint='bitnet_model.py' exists=True, 1 model entries
│       ├── hybrid_mamba/
│       │   ├── [x] README.md — UTF-8 Markdown verified (7 lines, 1 headings, 0 relative file links resolved cleanly)
│       │   ├── [x] engine.json — json.loads PASS; id='hybrid_mamba', entrypoint='hybrid_mamba_model.py' exists=True, 1 model entries
│       │   └── [x] hybrid_mamba_model.py — py_compile + trace.Trace running CPU HybridMambaLM check + 2-step smoke train & checkpoint save in temp dir (trace.Trace executed 178/219...
│       ├── latent_diffusion/
│       │   ├── [x] README.md — UTF-8 Markdown verified (16 lines, 2 headings, 0 relative file links resolved cleanly)
│       │   ├── [x] diffusion_model.py — py_compile + trace.Trace + tests/test_visual_engines.py running CPU generate/restyle/repair smoke/eval/export & core safetensors transfer...
│       │   ├── [x] engine.json — json.loads PASS; id='latent_diffusion', entrypoint='diffusion_model.py' exists=True, 3 model entries
│       │   └── [x] requirements.txt — Parsed 4 requirement specifications cleanly
│       ├── multimodal_omni/
│       │   ├── [x] README.md — UTF-8 Markdown verified (7 lines, 1 headings, 1 relative file links resolved cleanly)
│       │   ├── [x] engine.json — json.loads PASS; id='multimodal_omni', entrypoint='omni_model.py' exists=True, 3 model entries
│       │   ├── [x] omni_model.py — py_compile + trace.Trace running CPU OmniTransformerLM smoke (audio=True) + check (--no-audio) in temp dir (trace.Trace executed 173/214 ...
│       │   └── [x] vlm_describe.py — py_compile + trace.Trace + tests/test_visual_engines.py running CPU describe smoke/eval/export in temp dir (trace.Trace executed 131/173 ...
│       ├── transformer_torch/
│       │   ├── [x] README.md — UTF-8 Markdown verified (18 lines, 1 headings, 0 relative file links resolved cleanly)
│       │   ├── [x] __init__.py — py_compile + trace.Trace package import & exports (trace.Trace executed 4/6 raw lines)
│       │   ├── [x] chunked_loss.py — py_compile + trace.Trace running forward_hidden, chunked_masked_ce (train+eval+grad_ckpt), chunked_seq_logps & seq_len ValueError on CPU ...
│       │   ├── [x] ckpt_io.py — py_compile + trace.Trace + tests/test_checkpoint_recovery.py (11/11 PASS) verifying atomic save/verify/prev fallback/RNG/env metadata (tr...
│       │   ├── [x] config_322m.py — py_compile + trace.Trace ModelConfig/TrainConfig serialization & training tests (trace.Trace executed 44/86 raw lines)
│       │   ├── [x] engine.json — json.loads PASS; id='transformer_torch', entrypoint=None exists=n/a, 6 model entries
│       │   ├── [x] env.sh — bash -n PASS; sourced in isolated temp dir, verified ensure_env core + _repair_venv_shebangs rewrote stale shebang & set PYTHON_BIN
│       │   ├── [x] export_hf_and_gguf.py — py_compile + trace.Trace exporting tiny CPU checkpoint to SafeTensors + GPT-2 tokenizer files + provenance + --verify-parity PASS (trace....
│       │   ├── [x] prepare_shards.py — py_compile + trace.Trace running write_split_stream() + main() (tinystories & fineweb-edu) with mocked stream into temp dir (trace.Trace ...
│       │   ├── [x] provenance.py — py_compile + trace.Trace testing commercial clearance, blocked/unknown PermissionError, noncommercial override, SHA-256, and provenance.j...
│       │   ├── [x] requirements.txt — Parsed 8 requirement specifications cleanly
│       │   ├── [x] sample_bin.py — py_compile + trace.Trace running main() & KV-cached stream_generate() with scripted stdin on tiny CPU checkpoint (trace.Trace executed 14...
│       │   ├── [x] serve_api.py — py_compile + trace.Trace running generate_text() + live ThreadingHTTPServer GET /health, GET /v1/models, POST /v1/chat/completions, GET /...
│       │   ├── [x] test_sanity.py — py_compile + trace.Trace running tied embeddings, KV-cache equivalence (max_diff=2.38e-7), checkpoint resume, and RNG reproducibility on ...
│       │   ├── [x] train_bin.py — py_compile + trace.Trace + tests/test_train_bin_sigint.py running full CPU init-from 2-step train + eval + sample + best/latest save + --...
│       │   ├── [x] train_model_track.py — py_compile + trace.Trace running CPU 2-step smoke train & checkpoint save for all 4 tracks (distill, lora, grpo, sparse_moe) (trace.Trace...
│       │   └── [x] transformer_322m.py — py_compile + trace.Trace running forward, backward, grad_ckpt, chunked CE, KV-cache prefill+decode, clean_state_dict on CPU (CUDA-only ru...
│       ├── vision_cnn/
│       │   ├── [x] README.md — UTF-8 Markdown verified (19 lines, 2 headings, 0 relative file links resolved cleanly)
│       │   ├── [x] engine.json — json.loads PASS; id='vision_cnn', entrypoint='vision_cnn_model.py' exists=True, 6 model entries
│       │   ├── [x] requirements.txt — Parsed 4 requirement specifications cleanly
│       │   ├── [x] vision_cnn_model.py — py_compile + trace.Trace + tests/test_visual_engines.py running CPU sticker/upscale/restore/read/inspect/compare smoke/eval/export & core...
│       │   └── [x] vision_datasets.py — py_compile + trace.Trace + tests/test_visual_engines.py exercising all 6 synthetic dataset generators + MVTec commercial block (trace.Tra...
│       ├── [x] README.md — UTF-8 Markdown verified (16 lines, 2 headings, 1 relative file links resolved cleanly)
│       └── [x] __init__.py — py_compile + trace.Trace package import (trace.Trace executed 1/1 raw lines)
├── firmware/
│   └── symon-mining-os/
│       ├── bsp/
│       │   ├── allwinner-h616-whatsminer/
│       │   │   └── [x] sun50i-h616-whatsminer-cb6.dts — Compiled with dtc -I dts -O dtb (365 B valid DTB, SHA-256 verified via build_all.sh)
│       │   ├── am335x-bbb-antminer/
│       │   │   ├── package/
│       │   │   │   └── symon-minerd-ctl/
│       │   │   │       └── [x] Makefile — Executed Build/Prepare, Build/Compile, and Package/symon-minerd-ctl/install via make with mock OpenWrt rules.mk/package.mk; built & ran s... [FIXED: 1]
│       │   │   └── [x] am335x-symon-s19k-bbb.dts — Compiled with dtc -I dts -O dtb (433 B valid DTB, SHA-256 verified via build_all.sh)
│       │   └── zynq-xc7010-antminer/
│       │       ├── recipes-mining/
│       │       │   └── symon-minerd-ctl/
│       │       │       └── [x] symon-minerd-ctl_1.0.bb — Verified FILESEXTRAPATHS + SRC_URI resolution, LIC_FILES_CHKSUM MD5=1654322e28db964b20506a331ed02917 match, and executed do_compile + do_... [FIXED: 2]
│       │       ├── [x] boot.cmd — Compiled with mkimage -A arm -O linux -T script -C none -> boot.scr (960 B) and verified header via mkimage -l
│       │       ├── [x] symon-mining-zynq.its — Compiled FIT image via mkimage -f symon-mining-zynq.its symon-mining-xc7010.itb (73 KiB with SHA-256 hashes for fdt-xc7010 + ARMv7 daemon...
│       │       └── [x] zynq-symon-xc7010-antminer.dts — Compiled with dtc -@ -I dts -O dtb (2775 B valid DTB with symbols, bundled into FIT .itb and SHA-256 verified)
│       ├── common/
│       │   ├── include/
│       │   │   └── [x] symon_minerd.h — Compiled cleanly with -Wall -Wextra -Werror under x86_64 gcc, arm-linux-gnueabihf-gcc, aarch64-linux-gnu-gcc, static gcc, and C unit test...
│       │   ├── src/
│       │   │   └── [x] symon_minerd_ctl.c — Compiled -O2 -Wall -Wextra -Werror for x86_64/armv7/aarch64/static; 4/4 C unit test groups + CLI modes (--version/--low-power/--balanced/... [FIXED: 1]
│       │   └── tests/
│       │       └── [x] test_minerd_ctl.c — Compiled -O2 -Wall -Wextra -Werror and passed all 4/4 assertion groups (thermal cutoff, PSU brownout, triple-gated devfee, A/B boot failo...
│       ├── qemu/
│       │   └── [x] qemu_init.c — Compiled statically with gcc -static -O2 -Wall -Wextra -Werror, packed into initramfs, and booted live under qemu-system-x86_64 Linux 6.1...
│       ├── [x] .gitignore — Verified ignore pattern 'out/' matches build_all.sh default output directory
│       └── [x] build_all.sh — BASH_XTRACEFD (41/70 lines): bash -n + full build_all.sh (native C tests, x86_64/armv7/aarch64 cross-compile, 3 DTB, boot.scr, FIT .itb, ...
├── platform/
│   ├── agents/
│   │   ├── [x] ai-training-adaptation-engineer.md — YAML frontmatter valid (name=ai-training-adaptation-engineer, model=inherit, 4 valid tools, 2 verified skills); parity with sync_agents.p...
│   │   ├── [x] android-app-engineer.md — YAML frontmatter valid (name=android-app-engineer, model=inherit, 4 valid tools, 3 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] app-creation-coordinator.md — YAML frontmatter valid (name=app-creation-coordinator, model=pro, 3 valid tools, 4 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] apple-app-engineer.md — YAML frontmatter valid (name=apple-app-engineer, model=inherit, 4 valid tools, 3 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] automated-testing-engineer.md — YAML frontmatter valid (name=automated-testing-engineer, model=inherit, 4 valid tools, 2 verified skills); parity with sync_agents.py; 0 ...
│   │   ├── [x] backend-api-engineer.md — YAML frontmatter valid (name=backend-api-engineer, model=inherit, 4 valid tools, 3 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] browser-qa-engineer.md — YAML frontmatter valid (name=browser-qa-engineer, model=inherit, 2 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] chief-software-architect.md — YAML frontmatter valid (name=chief-software-architect, model=pro, 3 valid tools, 3 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] commercial-billing-engineer.md — YAML frontmatter valid (name=commercial-billing-engineer, model=pro, 2 valid tools, 2 verified skills); parity with sync_agents.py; 0 sec...
│   │   ├── [x] cuda-inference-optimizer.md — YAML frontmatter valid (name=cuda-inference-optimizer, model=pro, 4 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] database-engineer.md — YAML frontmatter valid (name=database-engineer, model=inherit, 4 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] devops-infra-engineer.md — YAML frontmatter valid (name=devops-infra-engineer, model=inherit, 2 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] embedded-linux-bsp-engineer.md — YAML frontmatter valid (name=embedded-linux-bsp-engineer, model=pro, 4 valid tools, 2 verified skills); parity with sync_agents.py; 0 sec...
│   │   ├── [x] frontend-ux-engineer.md — YAML frontmatter valid (name=frontend-ux-engineer, model=inherit, 4 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] fullstack-app-engineer.md — YAML frontmatter valid (name=fullstack-app-engineer, model=inherit, 4 valid tools, 4 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] licensing-supply-chain-auditor.md — YAML frontmatter valid (name=licensing-supply-chain-auditor, model=pro, 3 valid tools, 2 verified skills); parity with sync_agents.py; 0 ...
│   │   ├── [x] linux-distro-engineer.md — YAML frontmatter valid (name=linux-distro-engineer, model=pro, 4 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] model-architecture-engineer.md — YAML frontmatter valid (name=model-architecture-engineer, model=pro, 2 valid tools, 2 verified skills); parity with sync_agents.py; 0 sec...
│   │   ├── [x] release-packaging-engineer.md — YAML frontmatter valid (name=release-packaging-engineer, model=inherit, 4 valid tools, 3 verified skills); parity with sync_agents.py; 0 ...
│   │   ├── [x] repo-code-librarian.md — YAML frontmatter valid (name=repo-code-librarian, model=flash, 2 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   ├── [x] security-compliance-engineer.md — YAML frontmatter valid (name=security-compliance-engineer, model=pro, 3 valid tools, 2 verified skills); parity with sync_agents.py; 0 se...
│   │   ├── [x] sync_agents.py — py_compile OK; trace.Trace isolated tmpdir main() x2 (fresh+symlink-replace) generated 23 agents + AGENT-REGISTRY.md byte-identical to re...
│   │   ├── [x] technical-docs-engineer.md — YAML frontmatter valid (name=technical-docs-engineer, model=flash, 3 valid tools, 2 verified skills); parity with sync_agents.py; 0 secrets
│   │   └── [x] windows-app-engineer.md — YAML frontmatter valid (name=windows-app-engineer, model=inherit, 4 valid tools, 3 verified skills); parity with sync_agents.py; 0 secrets
│   ├── factory/
│   │   ├── [x] app_icon_generator.py — py_compile OK; trace.Trace executed all 3 themes (sigilcraft/specbench/else) + CLI main() 1024x1024 RGB PNG (zero alpha) & XML-valid SVG ...
│   │   ├── [x] archetypes.json — json.loads OK; 12 archetypes verified, all shared_components resolve in component-registry.json, 0 secrets [FIXED: 3]
│   │   ├── [x] component-registry.json — json.loads OK; 12 shared_components verified, 100% source paths exist in worktree, 0 secrets [FIXED: 3]
│   │   ├── [x] ios-install-queue.json — json.loads OK; 8 iOS apps verified, 8/8 portal/app/apple/<pkg_dir> exist, 0 secrets
│   │   ├── [x] pilot-benchmarks.json — json.loads OK; 7 measured pilot benchmarks + hardware baseline verified, 0 secrets
│   │   └── [x] scaffold.py — py_compile OK; trace.Trace executed all branches (--list, error guards, --dry-run, real tmpdir scaffold) (43/44 exec stmts, 61 traced lines)
│   ├── linux/
│   │   ├── [x] meta-symoneural-layer.conf — Parsed all 7 BitBake layer directives (compat=scarthgap); 0 secrets
│   │   ├── [x] server-packages.list — Parsed 19 unique Debian 13 package entries matching Debian naming syntax; 0 secrets
│   │   └── [x] workstation-packages.list — Parsed 24 unique Debian 13 package entries matching Debian naming syntax; 0 secrets
│   ├── mcp/
│   │   ├── [x] engineering-mcp-config.json — json.loads OK; 10 internal engineering MCP servers verified & isolated from customer Open MCP, 0 secrets
│   │   ├── [x] engineering.env.template — Parsed 24 env template keys; all 21 secret/credential fields empty; 0 committed secrets
│   │   ├── [x] package-engineering.json — json.loads OK; private=true npm engineering devDependencies (3 pinned packages), 0 secrets
│   │   └── [x] requirements-engineering.txt — Parsed 8 PEP-508 pinned requirements via packaging.requirements.Requirement; 0 secrets
│   ├── mobile/
│   │   ├── [x] apple-appstore-checklist.json — json.loads OK; auto_publish=false, 6 Apple App Store release gates verified, 0 secrets
│   │   └── [x] google-play-checklist.json — json.loads OK; auto_publish=false, 5 Google Play release gates verified, 0 secrets
│   ├── registry/
│   │   ├── [x] build_platform_catalog.py — py_compile OK; trace.Trace verified --check (115 caps), isolated write mode, worktree pip fallback (108 pkgs), and fixed abs-path FileNot... [FIXED: 2]
│   │   └── [x] capabilities_seed.json — json.loads OK; 115 unique capability seeds resolved with 0 unresolved tokens via build_platform_catalog.py, 0 secrets
│   └── skills/
│       ├── api-creation-and-integration/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=api-creation-and-integration, license set); 4 required sections present; 0 local links verified; parity with...
│       ├── app-packaging/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=app-packaging, license set); 4 required sections present; 0 local links verified; parity with sync_skills.py...
│       ├── architecture-selection/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=architecture-selection, license set); 4 required sections present; 0 local links verified; parity with sync_...
│       ├── automated-testing/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=automated-testing, license set); 4 required sections present; 0 local links verified; parity with sync_skill...
│       ├── browser-and-mobile-qa/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=browser-and-mobile-qa, license set); 4 required sections present; 0 local links verified; parity with sync_s...
│       ├── database-and-persistence/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=database-and-persistence, license set); 4 required sections present; 0 local links verified; parity with syn...
│       ├── docs-and-reproducibility/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=docs-and-reproducibility, license set); 4 required sections present; 0 local links verified; parity with syn...
│       ├── existing-source-reuse/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=existing-source-reuse, license set); 4 required sections present; 0 local links verified; parity with sync_s...
│       ├── frontend-design-and-ui/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=frontend-design-and-ui, license set); 4 required sections present; 0 local links verified; parity with sync_...
│       ├── linux-distro-build/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=linux-distro-build, license set); 4 required sections present; 0 local links verified; parity with sync_skil...
│       ├── local-ai-inference/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=local-ai-inference, license set); 4 required sections present; 0 local links verified; parity with sync_skil...
│       ├── mcp-server-dev/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=mcp-server-dev, license set); 4 required sections present; 0 local links verified; parity with sync_skills.p...
│       ├── mobile-store-prep/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=mobile-store-prep, license set); 4 required sections present; 0 local links verified; parity with sync_skill...
│       ├── model-training-and-eval/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=model-training-and-eval, license set); 4 required sections present; 0 local links verified; parity with sync...
│       ├── native-mobile-dev/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=native-mobile-dev, license set); 4 required sections present; 0 local links verified; parity with sync_skill... [FIXED: 1]
│       ├── prod-deploy-and-rollback/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=prod-deploy-and-rollback, license set); 4 required sections present; 0 local links verified; parity with syn...
│       ├── project-scaffolding/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=project-scaffolding, license set); 4 required sections present; 0 local links verified; parity with sync_ski...
│       ├── security-audit-and-maintenance/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=security-audit-and-maintenance, license set); 4 required sections present; 0 local links verified; parity wi...
│       ├── spec-and-requirements/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=spec-and-requirements, license set); 4 required sections present; 0 local links verified; parity with sync_s...
│       ├── tool-security-and-auth/
│       │   └── [x] SKILL.md — YAML frontmatter valid (name=tool-security-and-auth, license set); 4 required sections present; 0 local links verified; parity with sync_...
│       └── [x] sync_skills.py — py_compile OK; trace.Trace isolated tmpdir main() x2 (fresh+symlink-replace) generated 20 SKILL.md + SKILL-REGISTRY.md byte-identical to ... [FIXED: 1]
├── portal/
│   ├── app/
│   │   ├── android/
│   │   │   └── SymonTV/
│   │   │       ├── app/
│   │   │       │   ├── src/
│   │   │       │   │   ├── main/
│   │   │       │   │   │   ├── kotlin/
│   │   │       │   │   │   │   └── com/
│   │   │       │   │   │   │       └── symonsays/
│   │   │       │   │   │   │           └── tv/
│   │   │       │   │   │   │               ├── data/
│   │   │       │   │   │   │               │   ├── [x] SymonTvClient.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2... [FIXED: 1]
│   │   │       │   │   │   │               │   └── [x] SymonTvJsonParser.kt — Compiled by ./gradlew compileDebugKotlin + assembleDebug AND exercised at runtime by SymonTvParserTest (4/4 JUnit tests passed). [FIXED: 2]
│   │   │       │   │   │   │               ├── model/
│   │   │       │   │   │   │               │   └── [x] SymonTvModels.kt — Compiled by ./gradlew compileDebugKotlin + assembleDebug AND exercised at runtime by SymonTvParserTest (4/4 JUnit tests passed).
│   │   │       │   │   │   │               ├── ui/
│   │   │       │   │   │   │               │   ├── main/
│   │   │       │   │   │   │               │   │   ├── [x] SymonTvViewModel.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2... [FIXED: 1]
│   │   │       │   │   │   │               │   │   └── [x] TvUiComponents.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2...
│   │   │       │   │   │   │               │   └── theme/
│   │   │       │   │   │   │               │       ├── [x] Color.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2...
│   │   │       │   │   │   │               │       ├── [x] Theme.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2...
│   │   │       │   │   │   │               │       └── [x] Type.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2...
│   │   │       │   │   │   │               └── [x] MainActivity.kt — Compiled cleanly to Android DEX/APK by ./gradlew compileDebugKotlin + assembleDebug --rerun-tasks (SDK 36 / Kotlin 2.3.20 / Compose BOM 2... [FIXED: 1]
│   │   │       │   │   │   ├── res/
│   │   │       │   │   │   │   ├── drawable/
│   │   │       │   │   │   │   │   └── [x] tv_banner.png — PIL Image.verify() OK (320x180 RGB, 27419 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── drawable-xhdpi/
│   │   │       │   │   │   │   │   └── [x] tv_banner.png — PIL Image.verify() OK (320x180 RGB, 27419 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── mipmap-hdpi/
│   │   │       │   │   │   │   │   ├── [x] ic_launcher.png — PIL Image.verify() OK (72x72 RGB, 3590 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   │   └── [x] ic_launcher_round.png — PIL Image.verify() OK (72x72 RGB, 3590 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── mipmap-mdpi/
│   │   │       │   │   │   │   │   ├── [x] ic_launcher.png — PIL Image.verify() OK (48x48 RGB, 2144 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   │   └── [x] ic_launcher_round.png — PIL Image.verify() OK (48x48 RGB, 2144 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── mipmap-xhdpi/
│   │   │       │   │   │   │   │   ├── [x] ic_launcher.png — PIL Image.verify() OK (96x96 RGB, 5188 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   │   └── [x] ic_launcher_round.png — PIL Image.verify() OK (96x96 RGB, 5188 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── mipmap-xxhdpi/
│   │   │       │   │   │   │   │   ├── [x] ic_launcher.png — PIL Image.verify() OK (144x144 RGB, 8550 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   │   └── [x] ic_launcher_round.png — PIL Image.verify() OK (144x144 RGB, 8550 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── mipmap-xxxhdpi/
│   │   │       │   │   │   │   │   ├── [x] ic_launcher.png — PIL Image.verify() OK (192x192 RGB, 12319 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   │   └── [x] ic_launcher_round.png — PIL Image.verify() OK (192x192 RGB, 12319 bytes); packaged cleanly by Gradle assembleDebug.
│   │   │       │   │   │   │   ├── values/
│   │   │       │   │   │   │   │   ├── [x] strings.xml — xml.etree.ElementTree.parse() OK (root=resources); processed & merged by Android Gradle assembleDebug.
│   │   │       │   │   │   │   │   └── [x] themes.xml — xml.etree.ElementTree.parse() OK (root=resources); processed & merged by Android Gradle assembleDebug.
│   │   │       │   │   │   │   └── xml/
│   │   │       │   │   │   │       ├── [x] backup_rules.xml — xml.etree.ElementTree.parse() OK (root=full-backup-content); processed & merged by Android Gradle assembleDebug.
│   │   │       │   │   │   │       └── [x] data_extraction_rules.xml — xml.etree.ElementTree.parse() OK (root=data-extraction-rules); processed & merged by Android Gradle assembleDebug.
│   │   │       │   │   │   └── [x] AndroidManifest.xml — xml.etree.ElementTree.parse() OK (root=manifest); processed & merged by Android Gradle assembleDebug.
│   │   │       │   │   └── test/
│   │   │       │   │       └── kotlin/
│   │   │       │   │           └── com/
│   │   │       │   │               └── symonsays/
│   │   │       │   │                   └── tv/
│   │   │       │   │                       └── [x] SymonTvParserTest.kt — Compiled & executed by ./gradlew testDebugUnitTest --rerun-tasks (4/4 JUnit tests passed, 0 failures, 0.064s). [FIXED: 1]
│   │   │       │   ├── [x] .gitignore — Inspected .gitignore rules (1 lines); verified clean status with Gradle build artifacts ignored.
│   │   │       │   ├── [x] build.gradle.kts — Parsed & executed by Gradle 9.1.0 during `./gradlew testDebugUnitTest assembleDebug --rerun-tasks` (42/42 tasks BUILD SUCCESSFUL).
│   │   │       │   └── [x] proguard-rules.pro — Inspected ProGuard keep rule (`-keep class com.symonsays.tv.** { *; }`) referenced by app/build.gradle.kts release buildType.
│   │   │       ├── gradle/
│   │   │       │   ├── wrapper/
│   │   │       │   │   ├── [x] gradle-wrapper.jar — zipfile.testzip() OK (50 entries); executed by ./gradlew 9.1.0 for testDebugUnitTest + assembleDebug.
│   │   │       │   │   └── [x] gradle-wrapper.properties — Parsed & applied by Gradle 9.1.0 wrapper/build (`./gradlew testDebugUnitTest assembleDebug --rerun-tasks` BUILD SUCCESSFUL).
│   │   │       │   └── [x] libs.versions.toml — tomllib.loads() OK (sections=['libraries', 'plugins', 'versions']); resolved & compiled by Gradle 9.1.0 testDebugUnitTest + assembleDebug.
│   │   │       ├── [x] .gitignore — Inspected .gitignore rules (15 lines); verified clean status with Gradle build artifacts ignored.
│   │   │       ├── [x] build.gradle.kts — Parsed & executed by Gradle 9.1.0 during `./gradlew testDebugUnitTest assembleDebug --rerun-tasks` (42/42 tasks BUILD SUCCESSFUL).
│   │   │       ├── [x] gradle.properties — Parsed & applied by Gradle 9.1.0 wrapper/build (`./gradlew testDebugUnitTest assembleDebug --rerun-tasks` BUILD SUCCESSFUL).
│   │   │       ├── [x] gradlew — bash -n OK; executed directly (`./gradlew testDebugUnitTest assembleDebug --rerun-tasks`: 42/42 tasks BUILD SUCCESSFUL, 4/4 JUnit passed).
│   │   │       ├── [x] gradlew.bat — Inspected standard Gradle 9.1.0 Windows wrapper batch script (Windows cmd.exe runtime not native on Linux; paired Unix gradlew executed c...
│   │   │       └── [x] settings.gradle.kts — Parsed & executed by Gradle 9.1.0 during `./gradlew testDebugUnitTest assembleDebug --rerun-tasks` (42/42 tasks BUILD SUCCESSFUL).
│   │   ├── apple/
│   │   │   ├── FieldSnap/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── FieldSnap/
│   │   │   │   │   │   ├── Resources/
│   │   │   │   │   │   │   └── [x] fieldsnapicon.png — PIL Image.verify() OK (1024x1024 RGB, 11903 bytes); bundled as app icon via xtool dev build (FieldSnap.app).
│   │   │   │   │   │   ├── [x] CropLabTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] ExpenseVaultTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] FieldImageBridge.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] FieldSnapApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   └── [x] ScrubberTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   └── FieldSnapCore/
│   │   │   │   │       ├── [x] AspectCropEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (3/3 XCTest passed): llvm-cov 181/234 executable lines (77.4%) + cross-co...
│   │   │   │   │       ├── [x] ExifScrubberEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (3/3 XCTest passed): llvm-cov 597/693 executable lines (86.1%) + cross-co...
│   │   │   │   │       └── [x] ExpenseVaultStore.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (3/3 XCTest passed): llvm-cov 208/235 executable lines (88.5%) + cross-co...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── FieldSnapCoreTests/
│   │   │   │   │       └── [x] FieldSnapCoreTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (3/3 XCTest passed): llvm-cov 260/260 executable lines (100.0%) + cross-c...
│   │   │   │   ├── docs/
│   │   │   │   │   ├── [x] APP-STORE-LISTING.md — Parsed UTF-8 markdown (14 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] INSTALL.md — Parsed UTF-8 markdown (15 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] PRIVACY.md — Parsed UTF-8 markdown (15 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   └── [x] SPEC.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (10 top-level keys); consumed & packaged by xtool dev build (FieldSnap.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (3/3 XCTest passed) AND `xtool 1.20.1 dev build` (arm64-apple-ios FieldSnap.app Mac...
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (FieldSnap.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.fieldsnap, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing ...
│   │   │   ├── FocusLedger/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── FocusLedger/
│   │   │   │   │   │   ├── Resources/
│   │   │   │   │   │   │   └── [x] focusledgericon.png — PIL Image.verify() OK (1024x1024 RGB, 11970 bytes); bundled as app icon via xtool dev build (FocusLedger.app).
│   │   │   │   │   │   ├── [x] FocusLedgerApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] LedgerTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] ProjectsSettingsTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] RollupsExportTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   └── [x] TimerTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   └── FocusLedgerCore/
│   │   │   │   │       ├── [x] FocusLedgerRepository.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 52/60 executable lines (86.7%) + cross-comp...
│   │   │   │   │       ├── [x] FocusLedgerRollupAndExport.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 299/308 executable lines (97.1%) + cross-co...
│   │   │   │   │       ├── [x] FocusModels.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 64/77 executable lines (83.1%) + cross-comp...
│   │   │   │   │       └── [x] FocusTimerEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 124/169 executable lines (73.4%) + cross-co...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── FocusLedgerCoreTests/
│   │   │   │   │       └── [x] FocusLedgerCoreTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 287/287 executable lines (100.0%) + cross-c...
│   │   │   │   ├── docs/
│   │   │   │   │   ├── [x] APP-STORE-LISTING.md — Parsed UTF-8 markdown (9 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] INSTALL.md — Parsed UTF-8 markdown (12 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] PRIVACY.md — Parsed UTF-8 markdown (8 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   └── [x] SPEC.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (8 top-level keys); consumed & packaged by xtool dev build (FocusLedger.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (4/4 XCTest passed) AND `xtool 1.20.1 dev build` (arm64-apple-ios FocusLedger.app M...
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (FocusLedger.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.focusledger, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producin...
│   │   │   ├── LocalPulse/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── LocalPulse/
│   │   │   │   │   │   ├── Resources/
│   │   │   │   │   │   │   └── [x] localpulseicon.png — PIL Image.verify() OK (1024x1024 RGB, 12145 bytes); bundled as app icon via xtool dev build (LocalPulse.app).
│   │   │   │   │   │   ├── [x] EndpointsTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] JSONDiffTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] LocalPulseApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] NodeAndSettingsTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   └── [x] TLSCertsTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   └── LocalPulseCore/
│   │   │   │   │       ├── [x] EndpointProbeEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (5/5 XCTest passed): llvm-cov 135/219 executable lines (61.6%) + cross-co...
│   │   │   │   │       ├── [x] JSONDiffEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (5/5 XCTest passed): llvm-cov 147/171 executable lines (86.0%) + cross-co...
│   │   │   │   │       ├── [x] PulseWatchlistStore.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (5/5 XCTest passed): llvm-cov 108/139 executable lines (77.7%) + cross-co...
│   │   │   │   │       └── [x] TLSCertificateEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (5/5 XCTest passed): llvm-cov 110/177 executable lines (62.1%) + cross-co...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── LocalPulseCoreTests/
│   │   │   │   │       └── [x] LocalPulseCoreTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (5/5 XCTest passed): llvm-cov 228/228 executable lines (100.0%) + cross-c...
│   │   │   │   ├── docs/
│   │   │   │   │   ├── [x] APP-STORE-LISTING.md — Parsed UTF-8 markdown (9 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] INSTALL.md — Parsed UTF-8 markdown (12 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] PRIVACY.md — Parsed UTF-8 markdown (8 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] SPEC.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   └── [x] localpulse-icon.svg — xml.etree.ElementTree.parse() OK (root={http://www.w3.org/2000/svg}svg, 342 bytes).
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (10 top-level keys); consumed & packaged by xtool dev build (LocalPulse.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (5/5 XCTest passed) AND `xtool 1.20.1 dev build` (arm64-apple-ios LocalPulse.app Ma...
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (LocalPulse.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.localpulse, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing...
│   │   │   ├── PromptVault/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── PromptVault/
│   │   │   │   │   │   ├── Resources/
│   │   │   │   │   │   │   └── [x] promptvaulticon.png — PIL Image.verify() OK (1024x1024 RGB, 12179 bytes); bundled as app icon via xtool dev build (PromptVault.app).
│   │   │   │   │   │   ├── [x] PromptDiffTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] PromptVaultApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] StrictLocalEvalTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] TokenMatrixTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   └── [x] VaultTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   └── PromptVaultCore/
│   │   │   │   │       ├── [x] PromptDiffEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (6/6 XCTest passed): llvm-cov 130/162 executable lines (80.2%) + cross-co...
│   │   │   │   │       ├── [x] PromptTemplateEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (6/6 XCTest passed): llvm-cov 51/54 executable lines (94.4%) + cross-comp...
│   │   │   │   │       ├── [x] PromptVaultStore.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (6/6 XCTest passed): llvm-cov 166/184 executable lines (90.2%) + cross-co...
│   │   │   │   │       └── [x] TokenCostEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (6/6 XCTest passed): llvm-cov 182/189 executable lines (96.3%) + cross-co...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── PromptVaultCoreTests/
│   │   │   │   │       └── [x] PromptVaultCoreTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (6/6 XCTest passed): llvm-cov 205/211 executable lines (97.2%) + cross-co...
│   │   │   │   ├── docs/
│   │   │   │   │   ├── [x] APP-STORE-LISTING.md — Parsed UTF-8 markdown (9 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] INSTALL.md — Parsed UTF-8 markdown (11 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] PRIVACY.md — Parsed UTF-8 markdown (8 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   └── [x] SPEC.md — Parsed UTF-8 markdown (11 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (10 top-level keys); consumed & packaged by xtool dev build (PromptVault.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (6/6 XCTest passed) AND `xtool 1.20.1 dev build` (arm64-apple-ios PromptVault.app M...
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (PromptVault.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.promptvault, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producin...
│   │   │   ├── RavenCalc/
│   │   │   │   ├── Sources/
│   │   │   │   │   └── RavenCalc/
│   │   │   │   │       ├── Resources/
│   │   │   │   │       │   └── [x] ravencalcicon.png — PIL Image.verify() OK (1024x1024 RGB, 101490 bytes); bundled as app icon via xtool dev build (RavenCalc.app).
│   │   │   │   │       ├── [x] RavenCalcApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e... [FIXED: 1]
│   │   │   │   │       └── [x] RavenCalcRootView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (7 top-level keys); consumed & packaged by xtool dev build (RavenCalc.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by `xtool 1.20.1 dev build` producing arm64-apple-ios RavenCalc.app Mach-O (0 warnings). [FIXED: 1]
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.ravencalc, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing ...
│   │   │   ├── SigilCraft/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── SigilCraft/
│   │   │   │   │   │   ├── Resources/
│   │   │   │   │   │   │   └── [x] sigilcrafticon.png — PIL Image.verify() OK (1024x1024 RGB, 11678 bytes); bundled as app icon via xtool dev build (SigilCraft.app).
│   │   │   │   │   │   ├── [x] CanvasStudioView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] OfflineCutoutView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] SigilCraftApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] SigilImageBridge.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   └── [x] VaultAndCloudView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   └── SigilCraftCore/
│   │   │   │   │       ├── [x] SigilGeometryEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 120/196 executable lines (61.2%) + cross-co...
│   │   │   │   │       ├── [x] SigilMatteEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 256/298 executable lines (85.9%) + cross-co...
│   │   │   │   │       └── [x] SigilVaultStore.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 92/110 executable lines (83.6%) + cross-com...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── SigilCraftCoreTests/
│   │   │   │   │       └── [x] SigilCraftCoreTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 121/121 executable lines (100.0%) + cross-c...
│   │   │   │   ├── docs/
│   │   │   │   │   ├── [x] APP-STORE-LISTING.md — Parsed UTF-8 markdown (16 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] INSTALL.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] PRIVACY.md — Parsed UTF-8 markdown (12 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] SPEC.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] TEST-REPORT.md — Parsed UTF-8 markdown (11 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   └── [x] sigilcraft-icon.svg — xml.etree.ElementTree.parse() OK (root={http://www.w3.org/2000/svg}svg, 502 bytes).
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (12 top-level keys); consumed & packaged by xtool dev build (SigilCraft.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (4/4 XCTest passed) AND `xtool 1.20.1 dev build` (arm64-apple-ios SigilCraft.app Ma...
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (SigilCraft.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.sigilcraft, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing...
│   │   │   ├── SpecBench/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── SpecBench/
│   │   │   │   │   │   ├── Resources/
│   │   │   │   │   │   │   └── [x] specbenchicon.png — PIL Image.verify() OK (1024x1024 RGB, 10764 bytes); bundled as app icon via xtool dev build (SpecBench.app).
│   │   │   │   │   │   ├── [x] BitfieldAndRavenTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] FormulasTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   ├── [x] SpecBenchApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   │   └── [x] UnitsTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │   └── SpecBenchCore/
│   │   │   │   │       ├── [x] EngineeringFormulasEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 127/156 executable lines (81.4%) + cross-co...
│   │   │   │   │       ├── [x] SpecNotebookStore.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 67/81 executable lines (82.7%) + cross-comp...
│   │   │   │   │       └── [x] UnitDimensionEngine.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 19/61 executable lines (31.1%) + cross-comp...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── SpecBenchCoreTests/
│   │   │   │   │       └── [x] SpecBenchCoreTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (4/4 XCTest passed): llvm-cov 115/115 executable lines (100.0%) + cross-c...
│   │   │   │   ├── docs/
│   │   │   │   │   ├── [x] APP-STORE-LISTING.md — Parsed UTF-8 markdown (9 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] INSTALL.md — Parsed UTF-8 markdown (7 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] PRIVACY.md — Parsed UTF-8 markdown (7 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] SPEC.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   ├── [x] TEST-REPORT.md — Parsed UTF-8 markdown (10 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   │   │   └── [x] specbench-icon.svg — xml.etree.ElementTree.parse() OK (root={http://www.w3.org/2000/svg}svg, 482 bytes).
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (10 top-level keys); consumed & packaged by xtool dev build (SpecBench.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (4/4 XCTest passed) AND `xtool 1.20.1 dev build` (arm64-apple-ios SpecBench.app Mac...
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (SpecBench.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.specbench, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing ...
│   │   │   ├── SymoNeuralTVRestream/
│   │   │   │   ├── Public/
│   │   │   │   │   ├── [x] index.html — Validated HTML5 structure and element IDs matching player.js (#streamId, #tmpl, #btnStart, #btnStop, #log, #video); served live HTTP 200 ...
│   │   │   │   │   ├── [x] player.js — node --check OK (v24.19.0); executed startAndPlay(), playHls(), stop(), log() in Node VM DOM harness (0 errors); served live HTTP 200 app...
│   │   │   │   │   └── [x] styles.css — Validated CSS rules & SyMoNeuRaL dark charcoal custom properties; served live HTTP 200 text/css by SymoNeuralTVRestream.
│   │   │   │   ├── Scripts/
│   │   │   │   │   ├── [x] run.ps1 — Inspected PowerShell launcher (3 lines: ErrorActionPreference=Stop, swift build, swift run symoneural-tv-restream; PowerShell Windows run...
│   │   │   │   │   └── [x] run.sh — bash -n OK; safely executed with mocked `swift` on PATH verifying `swift build` and `swift run symoneural-tv-restream` invocations.
│   │   │   │   ├── Sources/
│   │   │   │   │   └── SymoNeuralTVRestream/
│   │   │   │   │       ├── [x] LogRequestsMiddleware.swift — swiftc -parse OK; compiled with Swift 6.4 + Hummingbird 2.29.0 (0 errors/warnings) and live-executed on 127.0.0.1:18943: GET /health (200... [FIXED: 1]
│   │   │   │   │       ├── [x] RestreamManager.swift — swiftc -parse OK; compiled with Swift 6.4 + Hummingbird 2.29.0 (0 errors/warnings) and live-executed on 127.0.0.1:18943: GET /health (200... [FIXED: 3]
│   │   │   │   │       └── [x] main.swift — swiftc -parse OK; compiled with Swift 6.4 + Hummingbird 2.29.0 (0 errors/warnings) and live-executed on 127.0.0.1:18943: GET /health (200... [FIXED: 2]
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; resolved Hummingbird 2.29.0 & built executable `symoneural-tv-restream` on Linux Swift 6.4 (0 errors, 0 warnings). [FIXED: 1]
│   │   │   │   └── [x] README.md — Parsed UTF-8 markdown (48 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   ├── SymonControl/
│   │   │   │   ├── Sources/
│   │   │   │   │   └── SymonControl/
│   │   │   │   │       ├── Resources/
│   │   │   │   │       │   └── [x] AppIcon.png — PIL Image.verify() OK (1024x1024 RGB, 68371 bytes); bundled as app icon via xtool dev build (SymonControl.app).
│   │   │   │   │       ├── [x] AdminConsoleTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] DotCompanionView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] IdeBridgeView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] OpsDashboardView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] SettingsSheetView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] SymonChatTabView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] SymonControlApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       └── [x] TrainingMonitorView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e... [FIXED: 1]
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (7 top-level keys); consumed & packaged by xtool dev build (SymonControl.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by `xtool 1.20.1 dev build` producing arm64-apple-ios SymonControl.app Mach-O (0 warnings). [FIXED: 1]
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (SymonControl.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.control, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing Sy...
│   │   │   ├── SymonKit/
│   │   │   │   ├── Sources/
│   │   │   │   │   ├── SymonInference/
│   │   │   │   │   │   └── [x] SymonInference.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 49/180 executable lines (27.2%) + cross-c...
│   │   │   │   │   └── SymonKit/
│   │   │   │   │       ├── [x] SymonAPIClient.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 40/221 executable lines (18.1%) + cross-c... [FIXED: 2]
│   │   │   │   │       ├── [x] SymonAdminClient.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 26/174 executable lines (14.9%) + cross-c... [FIXED: 2]
│   │   │   │   │       ├── [x] SymonAdminModels.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (3/3 XCTest passed): llvm-cov 0/8 executable lines (0.0%) + cross-compile...
│   │   │   │   │       ├── [x] SymonCustomerClient.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 21/241 executable lines (8.7%) + cross-co... [FIXED: 1]
│   │   │   │   │       ├── [x] SymonCustomerModels.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 5/34 executable lines (14.7%) + cross-com...
│   │   │   │   │       ├── [x] SymonDesignTokens.swift — swiftc -parse OK; compiled in Swift 6.4 Linux `swift test` (12/12 passed) and arm64-apple-ios xtool builds for all 9 iOS apps (pure stati...
│   │   │   │   │       ├── [x] SymonEndpoints.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 58/72 executable lines (80.6%) + cross-co... [FIXED: 1]
│   │   │   │   │       ├── [x] SymonModels.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 58/73 executable lines (79.5%) + cross-co...
│   │   │   │   │       ├── [x] SymonPalette.swift — swiftc -parse OK; compiled in Swift 6.4 Linux `swift test` (12/12 passed) and arm64-apple-ios xtool builds for all 9 iOS apps (pure stati...
│   │   │   │   │       └── [x] SymonTransport.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 180/219 executable lines (82.2%) + cross-...
│   │   │   │   ├── Tests/
│   │   │   │   │   └── SymonKitTests/
│   │   │   │   │       └── [x] SymonKitTests.swift — swiftc -parse OK; Swift 6.4 `swift test --enable-code-coverage` (12/12 XCTest passed): llvm-cov 656/666 executable lines (98.5%) + cross-... [FIXED: 1]
│   │   │   │   └── [x] Package.swift — swiftc -parse OK; evaluated by Swift 6.4 `swift test` (12/12 XCTest passed, 0 warnings) AND as local dependency in all 9 iOS arm64 xtool ...
│   │   │   ├── SymonSays/
│   │   │   │   ├── Sources/
│   │   │   │   │   └── symonsays/
│   │   │   │   │       └── [x] ContentView.swift — swiftc -parse OK; type-checked cleanly via `swiftc -typecheck -target arm64-apple-ios17.0` against real iPhoneOS27.2.sdk + compiled Symon...
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; verified Package.swift (Swift 6.0, depends on ../SymonKit) and type-checked ContentView.swift against iPhoneOS27.2 SDK ...
│   │   │   │   └── [x] README.md — Parsed UTF-8 markdown (21 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   │   ├── Symoneural/
│   │   │   │   ├── Sources/
│   │   │   │   │   └── Symoneural/
│   │   │   │   │       ├── Resources/
│   │   │   │   │       │   └── [x] symoneuralicon.png — PIL Image.verify() OK (319x319 RGBA, 33124 bytes); bundled as app icon via xtool dev build (Symoneural.app).
│   │   │   │   │       ├── [x] ContentView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] PublicAccountView.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       ├── [x] PublicToolsAndSuggestViews.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   │       └── [x] SyMoNeuRaLApp.swift — swiftc -parse OK; full Swift 6.4 iOS compilation & linking via `xtool 1.20.1 dev build` against iPhoneOS27.2.sdk -> Mach-O 64-bit arm64 e...
│   │   │   │   ├── [x] Info.plist — plistlib.loads() OK (8 top-level keys); consumed & packaged by xtool dev build (Symoneural.app Info.plist verified).
│   │   │   │   ├── [x] Package.swift — swiftc -parse OK; evaluated by `xtool 1.20.1 dev build` producing arm64-apple-ios Symoneural.app Mach-O (0 warnings). [FIXED: 1]
│   │   │   │   ├── [x] PrivacyInfo.xcprivacy — plistlib.loads() OK (3 top-level keys); consumed & packaged by xtool dev build (Symoneural.app Info.plist verified).
│   │   │   │   └── [x] xtool.yml — yaml.safe_load() OK (bundleID=com.symonsays.symoneural, iconPath & infoPath exist); executed directly by xtool 1.20.1 dev build producing...
│   │   │   └── [x] README.md — Parsed UTF-8 markdown (22 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   │   ├── linux/
│   │   │   └── symonoauth/
│   │   │       └── [x] app.py — py_compile OK; executed offscreen via QT_QPA_PLATFORM=offscreen /usr/bin/python3 with trace.Trace (276/513 lines executed): verified _wip... [FIXED: 2]
│   │   └── [x] README.md — Parsed UTF-8 markdown (7 lines); verified 0 broken relative markdown links and 0 stale repository path references.
│   ├── design/
│   │   └── [x] symon-design-tokens.json — Parsed via json.loads (v1.0.0); verified color/spacing/radius/typography/icon keys match portal/web/src/styles/theme.css.
│   ├── web/
│   │   ├── public/
│   │   │   ├── gallery/
│   │   │   │   ├── [x] symon-raster-studio.png — Verified binary integrity with Pillow Image.open().verify() + load(): PNG 768x768 RGB + served & rendered cleanly in Chrome.
│   │   │   │   ├── [x] symon-sigil-crest.svg — Parsed with xml.etree.ElementTree: XML/SVG 256x256, 12 child nodes, no unsafe tags; rendered in GalleryPage in Headless Chrome.
│   │   │   │   ├── [x] symon-sigil-orbital.svg — Parsed with xml.etree.ElementTree: XML/SVG 256x256, 4 child nodes, no unsafe tags; rendered in GalleryPage in Headless Chrome.
│   │   │   │   ├── [x] symon-sticker-compass.png — Verified binary integrity with Pillow Image.open().verify() + load(): PNG 512x512 RGBA + served & rendered cleanly in Chrome.
│   │   │   │   └── [x] symon-sticker-raven.png — Verified binary integrity with Pillow Image.open().verify() + load(): PNG 512x512 RGBA + served & rendered cleanly in Chrome.
│   │   │   └── [x] favicon.png — Verified binary integrity with Pillow Image.open().verify() + load(): PNG 128x128 RGBA + served & rendered cleanly in Chrome.
│   │   ├── src/
│   │   │   ├── apps/
│   │   │   │   ├── [x] registry.js — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   └── [x] useAppCatalog.js — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   ├── assets/
│   │   │   │   └── [x] symon-mark.png — Verified binary integrity with Pillow Image.open().verify() + load(): PNG 319x319 RGBA + imported & rendered in Vite/Chrome.
│   │   │   ├── components/
│   │   │   │   ├── [x] AdminAppAccess.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] AdminFeedbackTab.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] AdminMinioTab.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   │   ├── [x] AdminModals.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] AdminModelsTab.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] ApiKeysDialog.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] AppShell.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] ArtifactDrawer.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] ChatComposer.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] ChatMessageCards.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] ChatModals.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] CreditsDialog.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] FirstPartyAppCard.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] HistoryDialog.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] Icons.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   │   ├── [x] MiningControlSection.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   │   ├── [x] ModelMonitorView.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] OpenMcpAdminSection.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] PluginPickerDialog.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] RavenCalcGraph.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] RavenCalcWidget.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] RichCodeBlock.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] RichMessageRenderer.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   │   ├── [x] SiteDrawerNav.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] SymonDotDialog.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] TopBar.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] TrainingStudio.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   └── [x] WaitingLoungeCard.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   ├── nav/
│   │   │   │   └── [x] destinations.js — Executed in Node ESM with NODE_V8_COVERAGE (260 non-comment lines executed, 11 uncovered) + Headless Chrome CDP V8 coverage (217/231 mapp...
│   │   │   ├── pages/
│   │   │   │   ├── [x] AdministrationPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] AppPortalPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] GalleryPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] LandingPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   │   ├── [x] LearnPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] NotFoundPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] PortalPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   │   ├── [x] RavenCalcPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   │   └── [x] SymonChatPage.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39... [FIXED: 1]
│   │   │   ├── styles/
│   │   │   │   ├── [x] 01-base-and-landing.css — Parsed via PostCSS (58 rules, 0 at-rules, 263 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and veri...
│   │   │   │   ├── [x] 02-chat-shell.css — Parsed via PostCSS (153 rules, 2 at-rules, 695 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and ver...
│   │   │   │   ├── [x] 03-responsive-and-appshell.css — Parsed via PostCSS (126 rules, 7 at-rules, 460 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and ver...
│   │   │   │   ├── [x] 04-studio-and-benchmarks.css — Parsed via PostCSS (72 rules, 5 at-rules, 284 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and veri... [FIXED: 1]
│   │   │   │   ├── [x] 05-unified-workspace-and-queue.css — Parsed via PostCSS (175 rules, 10 at-rules, 757 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and ve...
│   │   │   │   ├── [x] 06-feedback-hig-and-apps.css — Parsed via PostCSS (156 rules, 4 at-rules, 677 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and ver...
│   │   │   │   ├── [x] app-portal.css — Parsed via PostCSS (33 rules, 1 at-rules, 127 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and veri...
│   │   │   │   ├── [x] apple-dark.css — Parsed via PostCSS (0 rules, 6 at-rules, 0 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and verifie...
│   │   │   │   └── [x] theme.css — Parsed via PostCSS (33 rules, 0 at-rules, 167 decls, 0 errors); 0 undefined CSS custom properties; bundled cleanly by Vite build and veri...
│   │   │   ├── utils/
│   │   │   │   ├── [x] api.js — Executed in Node ESM with NODE_V8_COVERAGE (37 non-comment lines executed, 0 uncovered) + Headless Chrome CDP V8 coverage (26/37 mapped l...
│   │   │   │   ├── [x] chatStatus.js — Executed in Node ESM with NODE_V8_COVERAGE (126 non-comment lines executed, 0 uncovered) + Headless Chrome CDP V8 coverage (120/120 mappe...
│   │   │   │   ├── [x] chatStorage.js — Executed in Node ESM with NODE_V8_COVERAGE (49 non-comment lines executed, 2 uncovered) + Headless Chrome CDP V8 coverage (22/50 mapped l...
│   │   │   │   ├── [x] formatters.js — Executed in Node ESM with NODE_V8_COVERAGE (22 non-comment lines executed, 3 uncovered) + Headless Chrome CDP V8 coverage (24/25 mapped l...
│   │   │   │   └── [x] svgSigil.js — Executed in Node ESM with NODE_V8_COVERAGE (57 non-comment lines executed, 2 uncovered) + Headless Chrome CDP V8 coverage (44/55 mapped l...
│   │   │   ├── [x] App.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   │   └── [x] main.jsx — Vite production build (0 errors/warnings) + Babel AST (0 unresolved) + real Headless Chrome CDP walkthrough (desktop 1280x860 & mobile 39...
│   │   ├── [x] index.html — Parsed via html.parser (verified /favicon.png & /src/main.jsx exist); built into dist/index.html by Vite 6.4.6 and loaded cleanly in Head...
│   │   ├── [x] package.json — Parsed via json.loads; verified scripts and dependencies match pnpm-lock.yaml; executed `vite build` cleanly (0 errors/warnings).
│   │   ├── [x] pnpm-lock.yaml — Parsed via yaml.safe_load (lockfileVersion 9.0); verified importers['.'] dependency and devDependency specifiers match portal/web/package...
│   │   └── [x] vite.config.js — Executed directly by `vite build` (vite v6.4.6, 80 modules transformed, 0 errors/warnings, built in 1.23s) and `--sourcemap` build for br...
│   ├── [x] PORT — Parsed integer port 8000 (1..65535); read live by portal/flask_app.py::_read_port() and portal/run_portal.sh.
│   ├── [x] caddy_symontraining.caddy — Validated with `caddy validate --config portal/caddy_symontraining.caddy --adapter caddyfile` -> Valid configuration; confirmed reference...
│   ├── [x] flask_app.py — py_compile + stdlib trace.Trace (326 runtime-traced / 386 incl. module defs of 706 lines) covering all redirects (301 /ravencalc/->/calcu... [FIXED: 1]
│   ├── [x] requirements-flask.txt — Parsed 2 PEP 508 specifiers (flask>=3.0,<4.0, waitress>=3.0,<4.0) via packaging.requirements and verified installed versions in .venv sat...
│   └── [x] run_portal.sh — bash -n syntax pass + 4 isolated temp-dir executions testing missing dist/index.html (exit 1), missing flask/waitress (exit 1), portal .v...
├── scripts/
│   ├── lib/
│   │   ├── [x] model_ops.sh — BASH_XTRACEFD (78/356 lines): bash -n + sourced execution of symon_model_preflight, symon_model_prepare_data, symon_model_export_verify, ...
│   │   └── [x] preflight.sh — BASH_XTRACEFD (110/352 lines): bash -n + self-test + full T1..T20 test-preflight.sh (preflight tests: 23 pass, 0 fail)
│   ├── training/
│   │   └── symon-14b-coder-ladder/
│   │       ├── [x] run_coder_a.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   │       ├── [x] run_coder_b.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   │       ├── [x] run_coder_c.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   │       ├── [x] run_coder_d.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   │       ├── [x] run_coder_e.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   │       ├── [x] run_coder_f.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   │       ├── [x] run_rung.sh — BASH_XTRACEFD (16/43 lines): bash -n + executed ['symon-coder-a', 'check'] against real run_coder_rung.py in isolated temp root (rc=0) [FIXED: 1]
│   │       └── [x] run_symon_14b_coder.sh — BASH_XTRACEFD (2/4 lines): bash -n + executed ['check'] against real run_coder_rung.py in isolated temp root (rc=0)
│   ├── [x] build_apple_apps.sh — BASH_XTRACEFD (44/62 lines): bash -n + isolated fake HOME/SDK/stub xtool full build (SyMoNeuRaL.ipa + SymonControl-candidate.ipa) + missi... [FIXED: 1]
│   ├── [x] deploy-react-flask.sh — BASH_XTRACEFD (71/288 lines): bash -n + --help + T16..T19 + test_release_recovery_manifest (3/3 pass)
│   ├── [x] engineering_preflight.py — py_compile + trace.Trace isolated execution (169/243 lines): quick+full preflight, frontmatter parser, markdown render, CLI --json/--writ...
│   ├── [x] engineering_preflight.sh — BASH_XTRACEFD (7/13 lines): bash -n + executed --quick --json (13/13 pass) [FIXED: 1]
│   ├── [x] export_agy_history.py — py_compile + trace.Trace isolated execution (759/1012 lines): protobuf decoder, all 6 step types, secret scrubbing, fork/dup dedup, multi... [FIXED: 1]
│   ├── [x] gpu-governor.sh — BASH_XTRACEFD (38/56 lines): bash -n + isolated lock lifecycle: acquire, contention fail-closed (SYMONEURAL_OWNER_PID fix), mismatch refu... [FIXED: 2]
│   ├── [x] harden_host.sh — BASH_XTRACEFD (57/226 lines): bash -n + --help, --dry-run, --apply approval & non-root guards, --rollback non-root guard + set-e rollback... [FIXED: 1]
│   ├── [x] install_ios_portfolio.sh — BASH_XTRACEFD (164/391 lines): bash -n + --help/--check (non-mutating fix verified)/simulated USB install + real --check unittest pass [FIXED: 2]
│   ├── [x] install_symoncontrol_ios.sh — BASH_XTRACEFD (49/78 lines): bash -n + isolated default IPA build + --install mode + missing-SDK fail-closed [FIXED: 1]
│   ├── [x] migrate_swarms_db.py — py_compile + trace.Trace isolated execution (27/45 lines): all 4 branches (missing DSN rc=2, applied rc=0, up-to-date rc=0, SwarmsStoreCo...
│   ├── [x] ports.sh — BASH_XTRACEFD (26/45 lines): bash -n + executed read-only port map dashboard (rc=0)
│   ├── [x] recover_minio_artifacts.sh — BASH_XTRACEFD (9/19 lines): bash -n + executed --help via shared.storage.minio_recovery (rc=0)
│   ├── [x] release_manifest_tool.py — py_compile + trace.Trace isolated execution (53/79 lines): all 5 subcommands (plan/snapshot-live/snapshot-commit/apply/rollback+dry-run) ...
│   ├── [x] render_browser_gateway.py — py_compile + trace.Trace isolated execution (21/59 lines): render() valid Caddy handles + fail-closed port range validation
│   ├── [x] rollback-react-flask.sh — BASH_XTRACEFD (38/115 lines): bash -n + --help + T7/T11/T12/T19/T20 + test_release_recovery_manifest (3/3 pass)
│   ├── [x] snapshot-prior-release.sh — BASH_XTRACEFD (15/40 lines): bash -n + missing PRIOR_COMMIT guard + T20 + test_release_recovery_manifest (3/3 pass)
│   ├── [x] start_stack.sh — BASH_XTRACEFD (56/103 lines): bash -n + isolated fake stack & HOME running both stdio & http transport modes + SIGTERM cleanup trap
│   ├── [x] symon_app_factory.py — py_compile + trace.Trace isolated execution (568/890 lines): IPA validator (8 cases), XDG overlay, full run_cycle (test->sign->archive->d... [FIXED: 1]
│   ├── [x] symon_app_factory.sh — BASH_XTRACEFD (8/15 lines): bash -n + executed --help and queue in isolated SYMON_FACTORY_BUILD_ROOT [FIXED: 1]
│   ├── [x] symon_host_backup.sh — BASH_XTRACEFD (14/75 lines): bash -n + isolated mount-guard pass/fail + synthetic SQLite WAL hot-backup & PRAGMA quick_check [FIXED: 1]
│   ├── [x] symon_mining_rd.py — py_compile + trace.Trace isolated execution (428/622 lines): real firmware build+QEMU inside run_cycle, SQLite WAL, deliverables update, ... [FIXED: 2]
│   ├── [x] symon_mining_rd.sh — BASH_XTRACEFD (8/15 lines): bash -n + executed --help and queue in isolated SYMON_MINING_BUILD_ROOT [FIXED: 1]
│   ├── [x] symon_model_ops.sh — BASH_XTRACEFD (17/78 lines): bash -n + preflight/prepare (fixed symon_model_prepare_data)/export/commission + usage guards [FIXED: 1]
│   ├── [x] symon_watchdog.py — py_compile + trace.Trace isolated execution (633/939 lines): all 4 pipeline builders (missing long_context fix verified), log parser, cus... [FIXED: 1]
│   ├── [x] symon_watchdog_launch.sh — BASH_XTRACEFD (27/55 lines): bash -n + isolated launch of watchdog + active-PID duplicate guard (worktree venv fallback fix) [FIXED: 1]
│   ├── [x] symoncloud_storage.sh — BASH_XTRACEFD (183/463 lines): bash -n + mocked local rclone covering init/status/guard(ok+75)/push(file+dir+dry-run)/verify(ok+mismatch)... [FIXED: 1]
│   ├── [x] symonoauth.py — py_compile + trace.Trace isolated execution (128/253 lines): status/shred/exec (real SYMONOAUTH_FD pipe handoff)/ui/session live tmpfs AF...
│   ├── [x] symonoauth_replace_krunner.sh — BASH_XTRACEFD (63/122 lines): bash -n + isolated fake HOME/stub systemctl covering --help/--status/--dry-run/--apply(refuse+approved)/--r...
│   ├── [x] test-preflight.sh — BASH_XTRACEFD (464/886 lines): bash -n + executed full T1..T20 suite (preflight tests: 23 pass, 0 fail)
│   ├── [x] verify_fresh_holdout_no_overlap.py — py_compile + trace.Trace isolated execution (75/122 lines): missing rc=2, independent fixture rc=0, regression/frozen overlap detection rc=1
│   └── [x] verify_mount_identity.py — py_compile + trace.Trace isolated execution (37/58 lines): CLI valid mount rc=0 + wrong UUID fail-closed
├── shared/
│   ├── auth/
│   │   ├── [x] __init__.py — py_compile OK; trace.Trace 3/3 (100.0%) executable lines executed; verified all __all__ exports
│   │   └── [x] symonoauth.py — py_compile OK; trace.Trace 529/566 (93.5%) exec lines across SecretBuffer, harden_process_memory, SymonOAuthVault, pipe FD, mock HTTP log... [FIXED: 4]
│   ├── design/
│   │   ├── [x] __init__.py — py_compile OK; trace.Trace 3/3 (100.0%) executable lines executed; verified __all__ exports
│   │   └── [x] tokens.py — py_compile OK; trace.Trace 42/42 (100.0%) executable lines executed against live portal/design/symon-design-tokens.json + missing/corrupt...
│   ├── ipc/
│   │   ├── [x] __init__.py — py_compile OK; trace.Trace 7/7 (100.0%) executable lines executed; verified all __all__ exports
│   │   ├── [x] http_supervisor.py — py_compile OK; trace.Trace 87/91 (95.6%) exec lines via isolated local HTTP server & mocked Popen worker lifecycle (ensure_api_http_url, ...
│   │   ├── [x] stdio_proxy.py — py_compile OK; trace.Trace 301/328 (91.8%) exec lines via isolated temp NDJSON ASGI & JSON-RPC 2.0 MCP stdio child scripts (streaming, au... [FIXED: 2]
│   │   ├── [x] transport_state.py — py_compile OK; trace.Trace 82/83 (98.8%) exec lines in isolated tmp STATE_PATH (resolve_symon_python, UDS path, get/set/corrupt fallback,...
│   │   └── [x] uds_proxy.py — py_compile OK; trace.Trace 176/193 (91.2%) exec lines against live isolated temp AF_UNIX HTTP/1.1 server + mocked spawn early-exit & time... [FIXED: 1]
│   ├── storage/
│   │   ├── [x] __init__.py — py_compile OK; trace.Trace 4/4 (100.0%) executable lines executed; verified __all__ exports
│   │   ├── [x] artifact_guard.py — py_compile OK; tests/test_finetune_output_guard.py (3/3 PASS) + trace.Trace 75/80 (93.8%) exec lines (protected roots, symlinks, SYMON_GG...
│   │   ├── [x] minio_cli.py — py_compile OK; trace.Trace 95/96 (99.0%) exec lines (find_mc, list_artifacts success/err/missing/timeout, sync_action valid/invalid/missi... [FIXED: 1]
│   │   ├── [x] minio_recovery.py — py_compile OK; tests/test_minio_recovery.py (5/5 PASS) + real EphemeralMinioSession in tmpdir + trace.Trace 844/974 (86.7%) exec lines (r... [FIXED: 3]
│   │   └── [x] mount_guard.py — py_compile OK; tests/test_mount_identity_guard.py (8/8 PASS) + trace.Trace 227/276 (82.2%) exec lines (mountinfo parse, live read-only /M...
│   ├── [x] __init__.py — py_compile OK; trace.Trace 1/1 (100.0%) executable lines executed via package import
│   ├── [x] app_ids.py — py_compile OK; trace.Trace 4/4 (100.0%) executable lines executed; verified APP_ID regex & LOCAL_IDS
│   ├── [x] release_manifest.py — py_compile OK; tests/test_release_recovery_manifest.py (3/3 PASS) + trace.Trace 494/522 (94.6%) in-process exec lines (plan, live/git sna...
│   └── [x] serving_coordinator.py — py_compile OK; tests/test_serving_exclusivity_and_preemption.py (3/3 PASS) + trace.Trace 211/237 (89.0%) exec lines (ExclusiveWorkloadLoc...
├── systemd/
│   ├── symonstack.service.d/
│   │   ├── [x] hardening.conf.template — Instantiated under temp symonstack.service.d/hardening.conf; `systemd-analyze --user verify --recursive-errors=yes` rc=0 on systemd 257 (...
│   │   ├── [x] memlock.conf.template — Instantiated under temp symonstack.service.d/memlock.conf; `systemd-analyze --user verify --recursive-errors=yes` rc=0 (drop-in parsing c...
│   │   └── [x] react-flask.conf.template — Instantiated under temp symonstack.service.d/react-flask.conf; `systemd-analyze --user verify --recursive-errors=yes` rc=0 (drop-in parsi...
│   ├── [x] minio.service.template — systemd-analyze --user verify (0 warnings) + live user minio.service active (HTTP 200 /minio/health/live) [FIXED: 1]
│   ├── [x] symon-app-factory.service — `systemd-analyze --user verify --recursive-errors=yes` rc=0; WorkingDirectory, PATH dirs, scripts/symon_app_factory.py & `run-once` subco...
│   ├── [x] symon-app-factory.timer — `systemd-analyze --user verify --recursive-errors=yes` rc=0 alongside symon-app-factory.service
│   ├── [x] symon-backup.service.template — Instantiated to temp symon-backup.service; `systemd-analyze --user verify --recursive-errors=yes` rc=0; ExecStartPre/ExecStart paths veri...
│   ├── [x] symon-mining-rd.service — `systemd-analyze --user verify --recursive-errors=yes` rc=0; WorkingDirectory, PATH dirs, scripts/symon_mining_rd.py & `run-once` subcomm...
│   ├── [x] symon-mining-rd.timer — `systemd-analyze --user verify --recursive-errors=yes` rc=0 alongside symon-mining-rd.service
│   └── [x] symonstack.service — `systemd-analyze --user verify --recursive-errors=yes` rc=0 with all 3 drop-ins instantiated; WorkingDirectory, PATH dirs, EnvironmentFil...
├── tests/
│   ├── apps/
│   │   ├── [x] __init__.py — py_compile OK; trace.Trace executed 1/1 lines: Imported tests.apps package docstring cleanly
│   │   ├── [x] test_epg.py — py_compile OK; main-venv unittest 34/34 PASS (0 fail, 0 err), trace 216/397 lines in 4.96s
│   │   ├── [x] test_guide.py — py_compile OK; main-venv unittest 51/51 PASS (0 fail, 0 err), trace 395/633 lines in 3.35s
│   │   ├── [x] test_live.py — py_compile OK; main-venv unittest 43/43 PASS (0 fail, 0 err), trace 321/533 lines in 3.57s
│   │   ├── [x] test_ravencalc.py — py_compile OK; main-venv unittest 14/14 PASS (0 fail, 0 err), trace 80/168 lines in 5.95s
│   │   ├── [x] test_ravencalc_steps.py — py_compile OK; main-venv unittest 15/15 PASS (0 fail, 0 err), trace 110/198 lines in 5.58s
│   │   ├── [x] test_sigils.py — py_compile OK; main-venv unittest 27/27 PASS (0 fail, 0 err), trace 305/456 lines in 3.8s
│   │   ├── [x] test_streamer.py — py_compile OK; swarms-venv unittest 142/142 PASS (0 fail, 0 err), trace 1236/2221 lines in 40.45s; also verified 141/142 OK (1 cryptograp...
│   │   └── [x] test_voice.py — py_compile OK; main-venv unittest 33/33 PASS (0 fail, 0 err, 12 env-gated skip(s) (whisper-cli optional unbundled binary absent)), trace ...
│   ├── benchmarks/
│   │   ├── [x] __init__.py — py_compile OK; trace.Trace executed 1/1 lines: Imported tests.benchmarks package docstring cleanly
│   │   ├── [x] bench_client.py — py_compile OK; trace.Trace executed 206/275 lines: Exercised GpuVramSampler, percentile, summarize_records, build_uds_chat_payload, and s... [FIXED: 1]
│   │   ├── [x] benchmark_open_mcp.py — py_compile OK; trace.Trace executed 195/282 lines: Exercised _vram_used_mib and full main() orchestration with mocked OpenMcpGateway, Tes...
│   │   ├── [x] benchmark_transports_and_sdks.py — py_compile OK; trace.Trace executed 110/498 lines: Exercised _stats, _wait_tcp, _wait_http_health, and write_markdown_spec against existi...
│   │   ├── [x] benchmark_uds_hybrid.py — py_compile OK; trace.Trace executed 114/432 lines: Exercised _free_port, _stats, _wait_tcp, _http_get_bytes, _bench_http, _bench_direct_u...
│   │   ├── [x] benchmark_ultra_and_fair_queue.py — py_compile OK; trace.Trace executed 59/233 lines: Exercised _call_chat (200 SSE + 503 error) against ephemeral AF_UNIX server (live GPU m...
│   │   ├── [x] commercial_stress_report.json — json.loads validated (7386 bytes, top keys=['timestamp_utc', 'transport', 'gpu_telemetry', 'queue_telemetry', 'phases', 'cost_model', 'bi...
│   │   ├── [x] mcp_e2e_benchmark.json — json.loads validated (22953 bytes, top keys=['generated_at_utc', 'model', 'transport', 'probe_summary', 'servers', 'e2e_comparisons', 'wa...
│   │   ├── [x] stress_test_commercial.py — py_compile OK; trace.Trace executed 144/442 lines: Exercised _call_chat_sse (200/402/conn-err), _call_image (200/500/conn-err), and _cost...
│   │   ├── [x] transport_benchmark.json — json.loads validated (9469 bytes, top keys=['schema', 'measured_utc', 'cpp_llm', 'layers'])
│   │   ├── [x] uds_hybrid_benchmark.json — json.loads validated (3180 bytes, top keys=['timestamp_utc', 'endpoint_benchmarked', 'modes', 'live_hybrid_uds_inference'])
│   │   └── [x] ultra_optimization_report.json — json.loads validated (2566 bytes, top keys=['timestamp_utc', 'ultra_quality_3w', 'fair_queue_mix_2ultra_2std', 'billing_audit'])
│   ├── [x] _browser_harness.py — py_compile OK; trace.Trace executed 145/283 lines: Exercised find_chromium, free_port, NoRedirectHandler, http_raw, http_json, ensure_tes...
│   ├── [x] _stub_api_runner.py — py_compile OK; trace.Trace executed 81/120 lines: Exercised StubStreamingModelHook (status, generate_stream, generate, unload_checkpoint)...
│   ├── [x] run_graphite_checks.sh — bash -n OK; verified all 8 referenced .py targets exist; safely executed script with wrapper running real py_compile on all 8 targets + u...
│   ├── [x] test_admin_route_protection.py — py_compile OK; main-venv unittest 8/8 PASS (0 fail, 0 err), trace 119/192 lines in 11.84s
│   ├── [x] test_admin_training_launcher.py — py_compile OK; main-venv unittest 10/10 PASS (0 fail, 0 err), trace 435/656 lines in 15.6s
│   ├── [x] test_app_factory.py — py_compile OK; main-venv unittest 4/4 PASS (0 fail, 0 err), trace 102/124 lines in 13.79s
│   ├── [x] test_app_portal.py — py_compile OK; main-venv unittest 12/12 PASS (0 fail, 0 err), trace 218/274 lines in 6.73s [FIXED: 1]
│   ├── [x] test_architecture_governance.py — py_compile OK; main-venv unittest 6/6 PASS (0 fail, 0 err), trace 186/344 lines in 10.54s
│   ├── [x] test_backup_and_resilience.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 138/188 lines in 11.58s
│   ├── [x] test_billing_and_metering.py — py_compile OK; main-venv unittest 11/11 PASS (0 fail, 0 err), trace 600/903 lines in 16.02s
│   ├── [x] test_browser_gateway.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 150/213 lines in 4.98s [FIXED: 1]
│   ├── [x] test_chat_stop_and_no_guest.py — py_compile OK; main-venv unittest 4/4 PASS (0 fail, 0 err), trace 123/173 lines in 0.33s
│   ├── [x] test_checkpoint_recovery.py — py_compile OK; main-venv unittest 11/11 PASS (0 fail, 0 err), trace 245/370 lines in 10.54s
│   ├── [x] test_commercial_quality_audit.py — py_compile OK; main-venv unittest 4/4 PASS (0 fail, 0 err), trace 366/558 lines in 21.1s [FIXED: 2]
│   ├── [x] test_connector_grounding_and_chat_guard.py — py_compile OK; main-venv unittest 8/8 PASS (0 fail, 0 err), trace 312/483 lines in 13.08s
│   ├── [x] test_customer_api_keys_dot_and_ide_bridge.py — py_compile OK; main-venv unittest 8/8 PASS (0 fail, 0 err), trace 394/629 lines in 13.11s
│   ├── [x] test_customer_chat_switch.py — py_compile OK; main-venv unittest 7/7 PASS (0 fail, 0 err), trace 264/452 lines in 13.75s
│   ├── [x] test_engine_apps_and_apple.py — py_compile OK; main-venv unittest 4/4 PASS (0 fail, 0 err), trace 101/151 lines in 11.16s
│   ├── [x] test_engineering_platform.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 79/109 lines in 11.42s
│   ├── [x] test_export_agy_history.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 95/160 lines in 0.2s
│   ├── [x] test_finetune_output_guard.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 101/151 lines in 0.24s
│   ├── [x] test_graphite_browser_checks.py — py_compile OK; main-venv unittest 4/4 PASS (0 fail, 0 err), trace 434/760 lines in 15.95s
│   ├── [x] test_guest_trial_limit.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 122/171 lines in 11.14s
│   ├── [x] test_mcp_authorization.py — py_compile OK; main-venv unittest 6/6 PASS (0 fail, 0 err), trace 143/225 lines in 0.92s
│   ├── [x] test_mining_systems.py — py_compile OK; main-venv unittest 6/6 PASS (0 fail, 0 err), trace 176/336 lines in 11.62s
│   ├── [x] test_minio_recovery.py — py_compile OK; main-venv unittest 5/5 PASS (0 fail, 0 err), trace 182/243 lines in 0.34s
│   ├── [x] test_mount_identity_guard.py — py_compile OK; main-venv unittest 8/8 PASS (0 fail, 0 err), trace 190/262 lines in 0.28s
│   ├── [x] test_multi_sdk_and_transport.py — py_compile OK; main-venv unittest 5/5 PASS (0 fail, 0 err), trace 185/242 lines in 35.45s
│   ├── [x] test_open_mcp_gateway.py — py_compile OK; main-venv unittest 8/8 PASS (0 fail, 0 err), trace 323/475 lines in 11.81s
│   ├── [x] test_pipeline_wrapper_interrupt_isolation.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 99/175 lines in 0.13s
│   ├── [x] test_queue_guard_and_lounge.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 76/100 lines in 0.1s
│   ├── [x] test_ravencalc_integration.py — py_compile OK; main-venv unittest 7/7 PASS (0 fail, 0 err), trace 382/593 lines in 19.38s [FIXED: 1]
│   ├── [x] test_release_recovery_manifest.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 355/509 lines in 2.32s
│   ├── [x] test_repro_sft.py — py_compile OK; main-venv unittest 5/5 PASS (0 fail, 0 err), trace 151/215 lines in 7.9s
│   ├── [x] test_reviewed_route_access.py — py_compile OK; main-venv unittest 6/6 PASS (0 fail, 0 err), trace 52/62 lines in 0.16s
│   ├── [x] test_serving_exclusivity_and_preemption.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 168/343 lines in 2.09s
│   ├── [x] test_serving_reliability_fixtures.py — py_compile OK; main-venv unittest 8/8 PASS (0 fail, 0 err), trace 361/528 lines in 3.41s [FIXED: 1]
│   ├── [x] test_signin_parity.py — py_compile OK; main-venv unittest 5/5 PASS (0 fail, 0 err), trace 158/251 lines in 11.92s
│   ├── [x] test_site_navigation_and_minio.py — py_compile OK; main-venv unittest 4/4 PASS (0 fail, 0 err), trace 630/1137 lines in 25.74s
│   ├── [x] test_storage_overview.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 104/137 lines in 12.87s
│   ├── [x] test_stream_progressive.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 124/182 lines in 11.66s
│   ├── [x] test_stripe_sandbox_lifecycle.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 219/321 lines in 12.12s
│   ├── [x] test_suggest_feedback.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 394/580 lines in 18.52s
│   ├── [x] test_swarms_agent_integration.py — py_compile OK; swarms-venv unittest 11/11 PASS (0 fail, 0 err), trace 499/832 lines in 21.83s; also verified in main-venv (10 OK, 2 optio... [FIXED: 2]
│   ├── [x] test_symon_portal_browser.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 194/252 lines in 12.95s [FIXED: 2]
│   ├── [x] test_symon_portal_e2e_matrix.py — py_compile OK; main-venv unittest 1/1 PASS (0 fail, 0 err), trace 341/487 lines in 14.54s [FIXED: 3]
│   ├── [x] test_symoncloud_storage.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 96/126 lines in 0.6s
│   ├── [x] test_symonoauth_runtime.py — py_compile OK; swarms-venv unittest 7/7 PASS (0 fail, 0 err), trace 211/314 lines in 9.27s; also verified 7/7 PASS in main-venv [FIXED: 1]
│   ├── [x] test_sync_artifacts_content_verify.py — py_compile OK; main-venv unittest 6/6 PASS (0 fail, 0 err), trace 145/286 lines in 1.03s
│   ├── [x] test_train_bin_sigint.py — py_compile OK; main-venv unittest 1/1 PASS (0 fail, 0 err), trace 175/306 lines in 13.92s
│   ├── [x] test_unified_assistant.py — py_compile OK; main-venv unittest 2/2 PASS (0 fail, 0 err), trace 170/282 lines in 11.33s
│   ├── [x] test_user_memory_isolation.py — py_compile OK; main-venv unittest 3/3 PASS (0 fail, 0 err), trace 99/137 lines in 0.19s [FIXED: 1]
│   ├── [x] test_visual_engines.py — py_compile OK; main-venv unittest 6/6 PASS (0 fail, 0 err), trace 202/267 lines in 15.35s
│   └── [x] verify_stack.py — py_compile OK; trace.Trace executed 114/604 lines: Executed real test_1_layout_and_isolation, real test_2_bash_syntax, free_port/wait_htt...
├── training/
│   ├── docs/
│   │   ├── receipts/
│   │   │   ├── [x] 2026-12-08-reconciliation.md — UTF-8 valid (56 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-08-test-receipt.md — UTF-8 valid (53 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-admin-training-preflight-receipt.md — UTF-8 valid (173 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-chat-connector-grounding-receipt.md — UTF-8 valid (66 lines); 11 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-checkpoint-backup-receipt.md — UTF-8 valid (108 lines); 2 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-commercial-readiness-eval.json — json.loads OK (8 top-level keys)
│   │   │   ├── [x] 2026-12-09-design-live-readiness-receipt.md — UTF-8 valid (87 lines); 10 internal links verified (0 broken) [FIXED: 1]
│   │   │   ├── [x] 2026-12-09-layout-consolidation.md — UTF-8 valid (62 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-minio-storage-relocation.md — UTF-8 valid (91 lines); 1 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-sft-baseline-receipt.md — UTF-8 valid (74 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-sft-chat-7h-commercial-readiness-receipt.md — UTF-8 valid (157 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-unblock-7h-chat-sft-receipt.md — UTF-8 valid (188 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] 2026-12-09-wire-both-jobs-receipt.md — UTF-8 valid (165 lines); 0 internal links verified (0 broken)
│   │   │   └── [x] 2026-12-10-first_party_overnight_v2_status.json — json.loads OK (17 top-level keys)
│   │   ├── [x] CHECKPOINTS_PT_GUIDE.md — UTF-8 valid (115 lines); 1 internal links verified (0 broken) [FIXED: 1]
│   │   ├── [x] FILE-INVENTORY.md — UTF-8 valid (331 lines); 264 internal links verified (0 broken) [FIXED: 2]
│   │   ├── [x] HANDOFF.md — UTF-8 valid (213 lines); 0 internal links verified (0 broken)
│   │   ├── [x] LLM_Roadmap_Guide.pdf — %PDF- header & %%EOF valid; pdfinfo OK (4 pages, 612 x 792 pts (letter), 127,884 bytes)
│   │   ├── [x] PROJECT_ASSESSMENT.md — UTF-8 valid (55 lines); 0 internal links verified (0 broken)
│   │   ├── [x] ROADMAP_CHECKLIST.md — UTF-8 valid (127 lines); 13 internal links verified (0 broken) [FIXED: 1]
│   │   ├── [x] Symon_Imager_Vision_Roadmap_and_Plan.pdf — %PDF- header & %%EOF valid; pdfinfo OK (1 pages, 1684.08 x 1191.12 pts (A2), 177,070 bytes)
│   │   ├── [x] Symon_Model_Roadmap_and_Repo_Plan.pdf — %PDF- header & %%EOF valid; pdfinfo OK (1 pages, 1684.08 x 1191.12 pts (A2), 234,309 bytes)
│   │   ├── [x] Transformer_Visual_Reference_Guide.md — UTF-8 valid (194 lines); 1 internal links verified (0 broken) [FIXED: 1]
│   │   ├── [x] Transformer_Visual_Reference_Guide.pdf — %PDF- header & %%EOF valid; pdfinfo OK (12 pages, 612 x 792 pts (letter), 188,747 bytes)
│   │   ├── [x] build_brief_pdf.py — py_compile OK; trace.Trace executed main() -> valid 1-page A2 PDF (231228 B) in tmpdir (313 lines hit)
│   │   ├── [x] build_roadmap_pdf.py — py_compile OK; trace.Trace executed build_pdf() -> valid 4-page PDF (127884 B) in tmpdir (399 lines hit)
│   │   ├── [x] build_visual_brief_pdf.py — py_compile OK; trace.Trace executed main() -> valid 1-page A2 PDF (174512 B) in tmpdir (249 lines hit)
│   │   ├── [x] build_visual_guide_pdf.py — py_compile OK; trace.Trace executed build_pdf() both without log & with synthetic log -> valid 12-page PDF (179174 B, 933 lines hit) [FIXED: 2]
│   │   ├── [x] create.md — UTF-8 valid (98 lines); 3 internal links verified (0 broken) [FIXED: 1]
│   │   ├── [x] evidence.md — UTF-8 valid (132 lines); 0 internal links verified (0 broken)
│   │   └── [x] theory.md — UTF-8 valid (113 lines); 2 internal links verified (0 broken) [FIXED: 1]
│   ├── evals/
│   │   ├── [x] README.md — UTF-8 valid (9 lines); 1 internal links verified (0 broken)
│   │   ├── [x] symon_fullstack_ai_server_assignment.md — UTF-8 valid (73 lines); 2 internal links verified (0 broken)
│   │   └── [x] unified_capability_eval.py — py_compile OK; trace.Trace executed run_eval() with real OpenMcpGateway (tmp SQLite) + mocked stdio backend -> 11/11 checks passed (129 l...
│   ├── symon-0.5b-nano/
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-0.5b-nano' matches dir, engine='transformer_torch' dir exists, in_registry=True
│   ├── symon-12b-vision/
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-12b-vision' matches dir, engine='multimodal_omni' dir exists, in_registry=True
│   ├── symon-14b-coder/
│   │   ├── code_lora/
│   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 1 internal links verified (0 broken)
│   │   │   ├── [x] checklist.md — UTF-8 valid (8 lines); 0 internal links verified (0 broken)
│   │   │   └── [x] run.sh — bash -n OK; isolated dispatch verified (`symon-14b-coder train check` & default `smoke`) + real symon_model_ops.sh preflight passed
│   │   ├── [x] README.md — UTF-8 valid (22 lines); 3 internal links verified (0 broken)
│   │   ├── [x] coder_adaptive.py — py_compile OK; trace.Trace verified CPUOffloadedAdamW.step(), GPUReceptiveTuner OOM/state, AdaptiveCurriculumScheduler all branches (223 ... [FIXED: 1]
│   │   ├── [x] coder_tasks.py — py_compile OK; trace.Trace verified 28/28 UNIT_TEST_TASKS verifiers, FIM/packing/extract_item_xy/build_fim_cache in tmpdir (314 lines hit)
│   │   ├── [x] ladder.json — json.loads OK; 7 ladder rungs verified (symon-coder-a, symon-coder-b, symon-coder-c, symon-coder-d, symon-coder-e, symon-coder-f, symon-1...
│   │   ├── [x] recipe.json — json.loads OK; id='symon-14b-coder' matches dir, engine='transformer_torch' dir exists, in_registry=True
│   │   └── [x] run_coder_rung.py — py_compile OK; trace.Trace verified check/eval/export/FSDP-gate CLI modes + KV-gen/RL/memmap/packed/eval/ckpt helpers in tmpdir (286 line...
│   ├── symon-14b-core/
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-14b-core' matches dir, engine='transformer_torch' dir exists, in_registry=True
│   ├── symon-14b-think/
│   │   ├── reasoning_grpo/
│   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 1 internal links verified (0 broken)
│   │   │   ├── [x] checklist.md — UTF-8 valid (8 lines); 0 internal links verified (0 broken)
│   │   │   └── [x] run.sh — bash -n OK; isolated dispatch verified (`symon-14b-think train check` & default `smoke`) + real symon_model_ops.sh preflight passed
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-14b-think' matches dir, engine='transformer_torch' dir exists, in_registry=True
│   ├── symon-21b-a3.6b-pro/
│   │   ├── moe/
│   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 1 internal links verified (0 broken)
│   │   │   ├── [x] checklist.md — UTF-8 valid (8 lines); 0 internal links verified (0 broken)
│   │   │   └── [x] run.sh — bash -n OK; isolated dispatch verified (`symon-21b-a3.6b-pro train check` & default `smoke`) + real symon_model_ops.sh preflight passed
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-21b-a3.6b-pro' matches dir, engine='transformer_torch' dir exists, in_registry=True
│   ├── symon-27b/
│   │   ├── data/
│   │   │   └── [x] symon_27b_sft.jsonl — all 262/262 lines parsed as valid JSON chat dialogues ending with assistant turn
│   │   ├── [x] README.md — UTF-8 valid (29 lines); 3 internal links verified (0 broken)
│   │   ├── [x] benchmark_symon27b.py — py_compile OK; trace.Trace executed full main() w/ mocked StdioEngineClient -> 12/12 ARENA_TASKS + all commissioning gates passed (285 li... [FIXED: 4]
│   │   ├── [x] commissioning_report.json — json.loads OK (20 top-level keys)
│   │   ├── [x] finetune_symon27b.py — py_compile OK; trace.Trace verified resolve_isolated_target_gguf() guard, encode_sft_rows() on all 262 real JSONL rows, and main() CLI (1... [FIXED: 1]
│   │   └── [x] production_baseline.json — json.loads OK (10 top-level keys)
│   ├── symon-2b-bit/
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-2b-bit' matches dir, engine='bitnet_158' dir exists, in_registry=True
│   ├── symon-322m-instruct/
│   │   ├── align/
│   │   │   ├── dpo/
│   │   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 1 internal links verified (0 broken)
│   │   │   │   ├── [x] checklist.md — UTF-8 valid (8 lines); 0 internal links verified (0 broken)
│   │   │   │   ├── [x] run.sh — bash -n OK; isolated mirror ran `check` (real provenance=CLEARED), `smoke --help`, and invalid-mode exit 2
│   │   │   │   └── [x] train_dpo.py — py_compile OK; trace.Trace verified pair encoding, prepare_dpo_dataset, dpo_step_loss, evaluate_dpo, save_dpo_checkpoints, get_lr, --prep...
│   │   │   └── [x] run_live_teach.sh — bash -n OK; isolated mirror ran `--help` through real engine/learning/live_teach.py (rc=0)
│   │   ├── deploy/
│   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 1 internal links verified (0 broken)
│   │   │   ├── [x] checklist.md — UTF-8 valid (8 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] run.sh — bash -n OK; isolated mirror executed [['help'], ['export', '--help'], ['serve', '--help']] cleanly (rc=0)
│   │   │   ├── [x] run_export.sh — bash -n OK; isolated mirror executed [['--help']] cleanly (rc=0)
│   │   │   └── [x] run_serve.sh — bash -n OK; isolated mirror executed [['--help']] cleanly (rc=0)
│   │   ├── pretrain/
│   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] run_10k.sh — bash -n OK; isolated mirror executed `--help` through real engine script (rc=0)
│   │   │   ├── [x] run_14k.sh — bash -n OK; isolated mirror executed `--help` through real engine script (rc=0)
│   │   │   ├── [x] run_15k.sh — bash -n OK; isolated mirror executed `--help` through real engine script (rc=0)
│   │   │   ├── [x] run_8k.sh — bash -n OK; isolated mirror executed `--help` through real engine script (rc=0)
│   │   │   └── [x] sample.sh — bash -n OK; isolated mirror executed `--help` through real engine script (rc=0)
│   │   ├── sft/
│   │   │   ├── [x] README.md — UTF-8 valid (10 lines); 1 internal links verified (0 broken)
│   │   │   ├── [x] REPRO_SFT.md — UTF-8 valid (44 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] checklist.md — UTF-8 valid (8 lines); 0 internal links verified (0 broken)
│   │   │   ├── [x] repro_sft.py — py_compile OK; trace.Trace ran tests/test_repro_sft.py (5/5 OK) + CLI verify on 2k split (164 lines hit) [FIXED: 3]
│   │   │   ├── [x] run.sh — bash -n OK; isolated mirror executed [['help'], ['smoke', '--help'], ['full', '--help']] through real train_sft.py (rc=0)
│   │   │   ├── [x] run_2day_pipeline.sh — bash -n OK; full multi-stage pipeline executed cleanly with stubbed stage launchers in isolated mirror (3 stages verified)
│   │   │   ├── [x] run_coder_sft.sh — bash -n OK; isolated mirror executed [['smoke', '--help'], ['run', '--help']] through real train_sft.py (rc=0)
│   │   │   ├── [x] run_instruct_4k.sh — bash -n OK; isolated mirror executed [['run', '--help']] through real train_sft.py (rc=0)
│   │   │   ├── [x] run_overnight_chat.sh — bash -n OK; full multi-stage pipeline executed cleanly with stubbed stage launchers in isolated mirror (3 stages verified)
│   │   │   ├── [x] run_sft_full.sh — bash -n OK; isolated mirror executed [['--help']] through real train_sft.py (rc=0)
│   │   │   ├── [x] run_smoke.sh — bash -n OK; isolated mirror executed [['--help']] through real train_sft.py (rc=0)
│   │   │   └── [x] train_sft.py — py_compile OK; trace.Trace verified dialogue masking, oasst2 parser, prepare_sft_dataset, make_batch, evaluate_sft, sample_chat, save_che...
│   │   ├── [x] README.md — UTF-8 valid (19 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-322m-instruct' matches dir, engine='transformer_torch' dir exists, in_registry=False
│   ├── symon-7b-omni/
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-7b-omni' matches dir, engine='multimodal_omni' dir exists, in_registry=True
│   ├── symon-8b-flow/
│   │   ├── [x] README.md — UTF-8 valid (13 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-8b-flow' matches dir, engine='hybrid_mamba' dir exists, in_registry=True
│   ├── symon-compare/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-compare' matches dir, engine='vision_cnn' dir exists, in_registry=True
│   ├── symon-describe/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-describe' matches dir, engine='multimodal_omni' dir exists, in_registry=True
│   ├── symon-generate/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-generate' matches dir, engine='latent_diffusion' dir exists, in_registry=True
│   ├── symon-inspect/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-inspect' matches dir, engine='vision_cnn' dir exists, in_registry=True
│   ├── symon-read/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-read' matches dir, engine='vision_cnn' dir exists, in_registry=True
│   ├── symon-repair/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-repair' matches dir, engine='latent_diffusion' dir exists, in_registry=True
│   ├── symon-restore/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-restore' matches dir, engine='vision_cnn' dir exists, in_registry=True
│   ├── symon-restyle/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-restyle' matches dir, engine='latent_diffusion' dir exists, in_registry=True
│   ├── symon-sticker/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-sticker' matches dir, engine='vision_cnn' dir exists, in_registry=True
│   ├── symon-upscale/
│   │   ├── [x] README.md — UTF-8 valid (24 lines); 0 internal links verified (0 broken)
│   │   └── [x] recipe.json — json.loads OK; id='symon-upscale' matches dir, engine='vision_cnn' dir exists, in_registry=True
│   ├── [x] .gitignore — valid gitignore patterns (7 lines); `git check-ignore training/watchdog.pid` matched [FIXED: 1]
│   ├── [x] Makefile — make -n passed on all 14 targets; all referenced scripts/engines verified present
│   ├── [x] README.md — UTF-8 valid (50 lines); 0 internal links verified (0 broken) [FIXED: 1]
│   ├── [x] hwinfo.txt — valid UTF-8 hardware telemetry snapshot (73 lines, RTX 5070 Ti verified)
│   ├── [x] registry.json — json.loads OK; schema=2, 20 registered models verified (active_local=symon-27b)
│   ├── [x] requirements.txt — parsed 7 deps, all installed in .venv (torch==2.15.0, numpy==2.5.5, tiktoken==0.14.0, datasets==5.2.0, tqdm==4.70.1, tensorboard==2.22.0,...
│   ├── [x] sync_artifacts.sh — bash -n OK; tests/test_sync_artifacts_content_verify.py (6/6 OK) + mocked list/cloud-dry-run/usage verified in tmpdir
│   └── [x] test_all.py — py_compile OK; trace.Trace executed full main() -> 11/11 end-to-end tests passed on CPU (224 lines hit) [FIXED: 2]
├── [x] .env.example — Parsed 8 KEY=VALUE entries with zero live secrets; verified referenced scripts/symonoauth.py, scripts/migrate_swarms_db.py, bridges/mcp-o...
├── [x] .gitignore — Validated 20 ignore/negation rules via `git check-ignore --no-index` (.env ignored, .env.example unignored, weights/DBs/keys ignored, .ag...
├── [x] AGENTS.md — 8/8 relative links verified; single-authority governance validated by tests/test_architecture_governance.py 6/6 PASS
├── [x] Makefile — All 51/51 targets pass `make -n` with 100% .PHONY parity; `make help` exits 0; all referenced scripts and host commands verified present
├── [x] PORTS.md — Structure and port/transport registry verified consistent with systemd/symonstack.service and scripts/ports.sh
├── [x] PROJECT-MAP.md — All 160/160 relative file links and TOC #anchors verified (0 broken) after fixing moved paths, em-dash anchors, and gitignored artifact l... [FIXED: 3]
├── [x] README.md — All 13/13 relative links verified (0 broken); referenced scripts & commands verified present
├── [x] RELEASE-NOTES.md — All 11/11 relative links verified (0 broken)
├── [x] SymonStack.code-workspace — Parsed cleanly with json.loads(); folder path `.` verified as existing directory
├── [x] requirements.txt — Parsed all 19 PEP-508 requirement lines via packaging.requirements.Requirement + --extra-index-url; 17/19 installed & satisfied in .venv ...
└── [x] symonstack.md — Generated from exact git ls-files / tree --gitignore 1:1 parity check (0 missing, 0 unchecked, 0 blocked)
```
