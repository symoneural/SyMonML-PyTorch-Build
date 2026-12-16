# SyMoNeuRaL — Repository-Wide Architectural Coverage Register

Authoritative classification ledger governed by [`.agents/rules/architecture.md`](../.agents/rules/architecture.md), [`.agents/rules/git-checkpoints.md`](../.agents/rules/git-checkpoints.md), [`.agents/skills/symoneural-architecture/SKILL.md`](../.agents/skills/symoneural-architecture/SKILL.md), and [`.agents/skills/symoneural-progressive-development/SKILL.md`](../.agents/skills/symoneural-progressive-development/SKILL.md).

> **Classification Key**
> - **`compliant`** — Explicit single owner, clean top-down decomposition, acyclic dependency direction, readable execution path, and separated concerns.
> - **`requires_refinement`** — Works functionally (passes tests), but exhibits monolithic coupling, mixed layers, duplicated config/truth, or cross-zone import leaks queued for contract-preserving decomposition.
> - **`exempt_with_justification`** — Upstream third-party source, external vendor bundle, generated build/distribution output, live runtime state/backup data, frozen experimental track, or worktree sandbox — **never** arbitrarily restructured.

---

## 1. Root Entry Points, Config & Operations Topology

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`Makefile`](../Makefile), `PORTS.md`, `requirements.txt`, `SymonStack.code-workspace` | L1 Root & L2 Config | Core Platform | `compliant` | Declarative root command hub, single root `.venv` manifest, documented port map. |
| [`AGENTS.md`](../AGENTS.md) | L2 Config & Governance | Engineering Governance | `compliant` | Single root instructions (`AGENTS.md` discovered natively; zero project `CLAUDE.md` or `GEMINI.md` — Claude Code inherits globally via `~/.claude/CLAUDE.md`); Sections 5–6 reconcile with `.agents/rules/`. |
| [`PROJECT-MAP.md`](../PROJECT-MAP.md), `README.md` | L2 Docs & Entry | Technical Docs | `compliant` | Verified operational runbook & project map grounded in on-disk paths and receipts. |
| [`systemd/`](../systemd/) (`symonstack.service`, `symon-app-factory.*`, `symon-mining-rd.*`) | L1 Init & L8 Deploy | DevOps / Infra | `compliant` | Clean user-systemd units; runtime drop-ins live only in `~/.config/systemd/user/symonstack.service.d/`; secrets loaded out-of-tree from `~/.config/symon/`. |

---

## 2. Engine Zone (`engine/`)

### 2.1 `engine/api/` (FastAPI Engine Core, Hooks & Adapters)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| `shared/{auth,ipc,storage}/` (`auth/symonoauth.py`; `ipc/{__init__,transport_state,stdio_proxy,uds_proxy,http_supervisor}.py`; `storage/minio_cli.py`; `release_manifest.py`; `app_ids.py`) | L3 Transport, Auth & Storage CLI | Core / Shared Primitives | `compliant` | Zone-neutral machine-local IPC layer (R1 `d06081d`), shared MinIO CLI helpers (R13 `c01489f`), release manifest, and zero-disk SymonOAuth authenticate-and-shred runtime (`shared/auth/symonoauth.py`) consumed cleanly across zones with zero upward coupling. |
| [`engine/api/app.py`](../engine/api/app.py) (`__init__.py` + canonical `engine.api.app`), `schemas.py`, `dependencies.py`, `routes/` (`__init__.py` + core routers including `swarms.py`, `app_portal.py`, `app_gateway.py` + `3` chat helpers + `apps.py` + `7` app routers: `ravencalc.py`, `sigils.py`, `streamer.py`, `streamer_guide.py`, `live.py`, `mining.py`, `voice.py`), `migrations/` (`001_create_swarms_runs.sql`) | L1 Root & L3 API | Backend API | `compliant` | Decomposed monolith into thin composition root, canonical package `engine.api.app` (zero `sys.modules["app"]` aliasing or `_API_DIR` path injection, R20), boundary schemas, `Depends` guards, unified `_ChatBillingSession`, centralized core + integrated-app `APIRouter` modules (including authenticated `/api/swarms/runs` with Neon Postgres `migrations/`), and explicit facade exports in `app.py`. |
| [`engine/api/webhook_edge.py`](../engine/api/webhook_edge.py) (`85`L) | L3 API & L5 Service | Backend API | `compliant` | Delegates local loopback IPC strictly through `shared.ipc` (R1 `d06081d`), removing illegal `engine -> portal` import. |
| `engine/api/stdio_server.py`, `inputs/`, `outputs/`, `set_password.py`, `run_api.sh`, `stripe_setup.sh`, `requirements.txt`, `PORT` | L1 Init, L3 IPC & L5 Service | Backend API | `compliant` | Compact transport/CLI wrappers and declarative provider registries (`inputs/`, `outputs/`). |
| [`engine/api/hooks/`](../engine/api/hooks/) (`training_hook.py` `551`L + `training_{catalog,discovery,preflight}.py`; `stripe_adapter.py` `320`L; `auth_crypto.py` `66`L + `auth_schema.py` `228`L; `open_mcp_{security,catalog,selection}.py`; `swarms_store.py` + `swarms_runner.py`) | L3/L4 Engine & L5 Service | Backend / AI Infra | `compliant` | Extracted cohesive training catalog/discovery/preflight modules (R4c `c43e2e8`), Stripe REST client (`stripe_adapter.py`, R4b), auth crypto/migrations (R4b), Open MCP security/catalog/selection layers (R4a), and Neon Postgres + Swarms SDK adapters (`swarms_store.py`, `swarms_runner.py`). |
| [`engine/api/hooks/custom_mcp_{store,oauth,service,directory}.py`](../engine/api/hooks/) + [`engine/api/routes/custom_mcp.py`](../engine/api/routes/custom_mcp.py) | L3 Auth & L5 Service & L6 Persistence | Backend / MCP | `compliant` | User-added remote MCP servers with OAuth (CIMD + PKCE S256, RFC 9728/8414/8707/9207). Layers: `0600` SQLite store (`store`), protocol client (`oauth`), handshake/tools/chat integration plus the "Connect X" verbatim preview card (`service`), official directory + MCP Registry lookup (`directory`), HTTP routes. Tests: `tests/test_custom_mcp_oauth.py`. |
| [`engine/api/hooks/billing_hook.py`](../engine/api/hooks/billing_hook.py) (`1,360`L), `auth_hook.py` (`1,003`L), `connector_hook.py` (`880`L), `open_mcp_gateway.py` (`718`L), `open_mcp_orchestrator.py` (`296`L), `ide_hook.py` (`692`L), `dot_hook.py` (`554`L), `feedback_hook.py` (`531`L) | L5 Service & L6 Persistence | Backend API | `requires_refinement` | External HTTP/crypto/catalog adapters were extracted in R4, while core SQLite persistence queries and workflow state remain co-located in hook classes for incremental SQLite repository separation later. |
| [`engine/api/hooks/cpp_openweight.py`](../engine/api/hooks/cpp_openweight.py) (`416`L), `cpp_hook.py` (`323`L), `cpp_stdio_client.py` (`293`L), `chat_guard.py`, `queue_guard.py`, `gpu_changer.py`, `backup_hook.py`, `telemetry_hook.py`, `model_hook.py`, `teach_hook.py`, `minio_hook.py`, `mcp_stdio_client.py`, `transport_switch.py`, `context_json.py` | L4 Inference & L6 Adapter | Inference / Runtime / Infra | `compliant` | Cohesive single-purpose modules wrapping native `symon-stdio`, stop-tag guards, VRAM leasing, SQLite hot backup, shared MinIO CLI (`shared.storage.minio_cli` in R13), canonical `engine.training.transformer_torch` loader (`R2`/R18), and transport switching (`shared.ipc`). *(`TS-01` fallback in `cpp_openweight.py` tracked in Section 7.)* |
| `engine/api/data/` (live SQLite WALs, `symon-api.sock`, backups, runtime JSONs, IDE attachments, training logs) | Zone 0 Runtime Data | Production Ops | `exempt_with_justification` | Live customer/production data (`Zone 0`). Gitignored; touched solely via verified APIs and online `backup_hook.py` snapshots. |

### 2.2 `engine/app/` (First-Party Capabilities & Domain Apps)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`engine/app/__init__.py`](../engine/app/__init__.py) & [`engine/app/first_party_registry.py`](../engine/app/first_party_registry.py) | L5 App Registry | Chief Architect / Apps | `compliant` | Pure capability registry (`apps_status()` + `FirstPartyAppSpec`, `standalone_route="/calculate/"`); HTTP router aggregation delegated to `engine/api/routes/apps.py` (R19). |
| [`engine/app/ravencalc/`](../engine/app/ravencalc/) (`ravencalc.py`, `symbolic.py`, `steps.py`, `plotter.py`) | L4 Symbolic Engine & L5 App | App Engineering | `compliant` | Pure SymPy computation isolated inside `symbolic.py`, `steps.py`, `plotter.py`, and declarative `OPERATIONS` table; HTTP router in `engine/api/routes/ravencalc.py` and tests in `tests/apps/test_ravencalc*.py` (R19). |
| [`engine/app/sigils/`](../engine/app/sigils/) (`pipeline.py`, `matte.py`, `render.py`, `png.py`, `listen.py`, `upload.py`, `cutout_worker.py`, `segment.py`) | L4 Vision/SVG & L5 App | Imager / Sigils | `compliant` | Pure SVG rendering, matte extraction, PNG encoding, and cutout pipeline (`SigilsInputError` domain exceptions, R5 + R19); HTTP router in `engine/api/routes/sigils.py` and tests in `tests/apps/test_sigils.py`. |
| [`engine/app/streamer/`](../engine/app/streamer/) (`sessions.py`, `codecs.py`, `hls_crypto.py`, `guide/`, `safefetch.py`, `epg.py`, `m3u.py`, `xtream.py`) | L4 Media & L5 App | SymonTV / Streamer | `compliant` | Pure M3U/Xtream/EPG/SSRF parsers, ffmpeg/nvenc builders, and HLS crypto (R5); HTTP routers in `engine/api/routes/streamer{,_guide}.py` and tests in `tests/apps/test_{epg,guide,streamer}.py` (R19). *(Monitor `sessions.py` length for future split.)* |
| [`engine/app/live/`](../engine/app/live/) (`obs.py`, `hls.py`, `verify_bridge.py`) | L5 App | Media / Live | `compliant` | Pure OBS control and HLS manifest handling; HTTP router in `engine/api/routes/live.py` and tests in `tests/apps/test_live.py` (R19). |
| [`engine/app/mining/`](../engine/app/mining/) (`adapters.py`, `fleet.py`, `profitability.py`, `devfee.py`) | L5 App | Mining Systems | `compliant` | Focused pure domain modules splitting hardware adapters, fleet state, profitability, and fee calculation; HTTP router in `engine/api/routes/mining.py` (R19). |
| [`engine/app/remix/`](../engine/app/remix/) (`symoneural_dj/`, `routes.py`, `tests/`, `THIRD-PARTY-LICENSES.md`) | L5 App | Audio / Remix | `compliant` (`exempt_with_justification`) | Self-contained GPL-boundary package with independent HTTP/test layout and license ledger (`certifi` MPL-2.0 isolation verified); excluded from layer-collapse assimilation (R19). |
| [`engine/app/voice/`](../engine/app/voice/) (`asr.py`, `tts.py`) | L4 Voice & L5 App | Voice Team | `compliant` | Clean pure ASR/TTS wrappers; HTTP router in `engine/api/routes/voice.py` and tests in `tests/apps/test_voice.py` (R19). |
| `engine/app/data/` (`sigils/renders/`) | Runtime Scratch | App Runtime | `exempt_with_justification` | Ephemeral generated sigil/render output directory; gitignored runtime state. |

### 2.3 `engine/cpp/` & `engine/storage/`

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`engine/cpp/symon_stdio.cpp`](../engine/cpp/symon_stdio.cpp), `apply_symon_arch.py`, `build_*.sh`, `run_llama_server.sh`, `PORT`, `README.md` | L4 Inference Runtime | CUDA / Inference | `compliant` | Thin first-party NDJSON `stdio` host + CUDA `sm_120a` build/patch adapter wrapping upstream `llama.cpp`. |
| `engine/cpp/src/` (`llama.cpp` upstream tree) | External Upstream | Third-Party Upstream | `exempt_with_justification` | Upstream `ggml-org/llama.cpp` source tree (gitignored). Wrapped rather than restructured; patched solely through controlled adapters (`apply_symon_arch.py`). |
| `engine/cpp/build/` | Build Output | Generated Binary | `exempt_with_justification` | Generated Ninja/CMake/CUDA binaries (`llama-server`, `symon-stdio`, `llama-quantize`); gitignored compilation output. |
| [`engine/storage/README.md`](../engine/storage/README.md), `PORT` | L2 Storage Spec | Infrastructure | `compliant` | Documents MinIO S3 service contract, loopback isolation, and SHA-256 verification workflow. |
| `engine/storage/minio-data/` | Legacy Data Backup | Infrastructure | `exempt_with_justification` | Retained rollback backup (`68G`) pending explicit owner deletion sign-off after `/MinIO/minio-data` relocation. |

---

## 3. Portal Zone (`portal/`)

### 3.1 Python Proxy, Design Tokens & Web Frontend (`portal/web/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`portal/flask_app.py`](../portal/flask_app.py), `run_portal.sh`, `PORT` | L1 Root & L3 Proxy | Portal / Edge | `compliant` | Serves built SPA with security headers (canonical `/calculate/` route + `301` redirect from `/ravencalc` & `/ravencalc/` preserving query strings, R21) and proxies `/api/*` & `/v1/*` cleanly over UDS/stdio/HTTP with zero `engine` Python imports. |
| `portal/stdio_bridge.py` *(removed)* | L3 Compatibility Shim | Portal / Shared IPC | Closed (`TS-03` retired) | Temporary shim removed after migrating all callers and deploy tooling onto [`shared/ipc/`](../shared/ipc/). |
| [`portal/design/symon-design-tokens.json`](../portal/design/symon-design-tokens.json) | L2 Config & L7 Tokens | Frontend / Apple UI | `compliant` | Single cross-platform token specification shared cleanly across React CSS variables and `SymonDesignTokens.swift`. |
| `portal/web/src/{apps,data,nav,utils,assets}/`, `utils/{chatStorage.js,formatters.js}`, `main.jsx`, `App.jsx`, `LandingPage.jsx`, `GalleryPage.jsx`, `LearnPage.jsx`, `RavenCalcPage.jsx`, `NotFoundPage.jsx`, `PortalPage.jsx` (`882`L) | L7 Frontend Web | Frontend / UX | `compliant` | Declarative routing (`destinations.js`), reusable app card registry (`apps/registry.js`), shared storage/formatting utilities (`chatStorage.js`, `formatters.js`), thin route pages. |
| [`portal/web/src/pages/SymonChatPage.jsx`](../portal/web/src/pages/SymonChatPage.jsx) (`2,446`L) & [`AdministrationPage.jsx`](../portal/web/src/pages/AdministrationPage.jsx) (`1,678`L) | L7 Frontend Page & State | Frontend / UX | `requires_refinement` | Dead inline parser removed, `ChatModals`, `chatStorage.js`, `AdminModelsTab`, `AdminFeedbackTab`, `AdminMinioTab`, and `AdminModals` extracted in R7 (`88dd2ca`); full controller hook extraction (`useChatSession`, `useAdminConsole`) remains queued incrementally. |
| [`portal/web/src/components/`](../portal/web/src/components/) (`RichMessageRenderer.jsx` `547`L + `RichCodeBlock.jsx` `280`L + `ChatMessageCards.jsx` `122`L, `ChatModals.jsx` `180`L, `Admin{ModelsTab,FeedbackTab,MinioTab,Modals}.jsx`, plus `TrainingStudio.jsx`, `ToolsPage.jsx` (Agents / Skills / Connectors), `RavenCalcWidget.jsx`, `McpConnectCard.jsx` (verbatim provider preview app card), `GpuHealthCard.jsx` (live GPU sidebar card via `/api/public/gpu-status`), etc.) | L7 Frontend UI | Frontend / UX | `compliant` (`Rich*`, `ChatModals`, `Admin*`); `requires_refinement` (`TrainingStudio`) | Rich markdown/code/card widgets and modal dialogs decomposed cleanly in R7 (`88dd2ca`); keep `TrainingStudio.jsx` modularized as new controls grow. |
| [`portal/web/src/styles/apple-dark.css`](../portal/web/src/styles/apple-dark.css) (`7`L entrypoint + `01`..`06` partials) & `theme.css` | L7 Styling | Frontend / UX | `compliant` | Split cleanly in R7 (`88dd2ca`) and renamed by UI domain (`01-base-and-landing`, `02-chat-shell`, `03-responsive-and-appshell`, `04-studio-and-benchmarks`, `05-unified-workspace-and-queue`, `06-feedback-hig-and-apps`) in R12 (`06d4fbd`) while removing dead `ArenaShowcase` & `CommercialInquiryModal` files. |
| `portal/web/{node_modules,dist}/`, `portal/web/public/gallery/` | L2 Vendor / L8 Build / Assets | Toolchain / Static | `exempt_with_justification` (`node_modules`, `dist`); `compliant` (`public/gallery`) | `node_modules/` and Vite `dist/` are third-party/generated outputs; `public/gallery/` holds approved static brand samples. |

### 3.2 Native Client Apps (`portal/app/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`portal/app/apple/SymonKit/`](../portal/app/apple/SymonKit/) (`SymonKit` + `SymonInference` + `SymonKitTests`) | L5 Shared Lib & L7 Native | Apple App Eng | `compliant` | Well-layered Swift 6 library (`SymonEndpoints`, `SymonDesignTokens`, `SymonTransport`, `SymonModels`, `SymonAPIClient`, `SymonAdminClient`, `SymonInference`, `9/9` unit tests passing); keep `SymonAdminModels.swift` (`707`L) split cleanly as admin models expand. |
| [`portal/app/apple/RavenCalc/`](../portal/app/apple/RavenCalc/), `SymonControl/`, `Symoneural/` | L7 Native Apps | Apple App Eng | `compliant` | Each app binds cleanly over `SymonKit` HTTP/SSE contracts with zero engine/weight vendoring and Linux `xtool` parity (`README.md`). |

---

## 4. Bridges Zone (`bridges/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`bridges/mcp-inputs/symon-public-intel/`](../bridges/mcp-inputs/symon-public-intel/) | L5 MCP & L6 Adapters | MCP Engineering | `compliant` | Clean vertical decomposition (`common.py`, `providers_general.py`, `providers_code.py`, `providers_science.py`, `providers_media.py`, `stdio_server.py`) with keyless public boundaries. |
| [`bridges/mcp-inputs/symon-weather/`](../bridges/mcp-inputs/symon-weather/) | L5 MCP Servers | MCP Engineering | `compliant` | Domain-packaged standalone MCP server with dedicated tests and env template. |
| [`bridges/mcp-outputs/symon-mcp/`](../bridges/mcp-outputs/symon-mcp/) & [`bridges/mcp-outputs/swarms-mcp/`](../bridges/mcp-outputs/swarms-mcp/) | L3 MCP Output & L5 Service | MCP Engineering | `compliant` | `symon-mcp` uses `shared.ipc` and `shared.storage.minio_cli`; `swarms-mcp` exposes `run_swarms_agent` & `get_swarms_run` for Antigravity IDE by delegating strictly over authenticated HTTP to `/api/swarms/runs` with zero duplicated business logic. |
| [`bridges/sdks/{python,rs,ts,swift}/`](../bridges/sdks/) | L5 Multi-Lang SDKs | SDK Engineering | `compliant` | Consolidated production SDK targets with dedicated test suites (`rs/target/` build dir is `exempt_with_justification`). |
| `bridges/sdks/experimental/` *(removed)* | Superseded Candidates | SDK R&D | Closed (`retired`) | Superseded C++20, Go, and WASI SDK variants removed after core consolidation; recoverable via Git history (`c784901` / tag `pre-release-2026-12-12`). |

---

## 5. Training Zone (`training/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| `engine/training/{bitnet_158,hybrid_mamba,latent_diffusion,multimodal_omni,vision_cnn}/` *(removed)* | L4 Model Engines | Model Architecture | Closed (`retired`) | Untrained architecture families removed 2026-12-16; recoverable via Git history. |
| [`engine/training/transformer_torch/`](../engine/training/transformer_torch/) (`config_322m.py` `86`L, `transformer_322m.py` `424`L, `train_bin.py` `574`L, `ckpt_io.py` `232`L) | L4 Model Engine | AI Training | `compliant` | Single canonical 322M model/config truth shared with `engine/api/hooks/model_hook.py` and `engine/learning/`, plus separated `ckpt_io.py` atomic save/load/resume helpers. |
| [`engine/learning/`](../engine/learning/) (`live_teach.py`, `capacity_monitor.py`, `modalities/`) | L4 Learning Engine | Continual Learning | `compliant` | Interactive BF16 live teaching, sysadmin VRAM/saturation advisor, and local vision/voice/telemetry adapters isolated cleanly from model tracks (`training/`). |
| [`training/symon-27b/`](../training/symon-27b/) (`finetune_symon27b.py`, `benchmark_symon27b.py`) & [`training/symon-14b-coder/`](../training/symon-14b-coder/) (`run_coder_rung.py` `816`L, `coder_tasks.py` `636`L, `coder_adaptive.py` `356`L) & `symon-322m-instruct/` | L4 Training & Evals | AI Training | `compliant` | Decomposed `run_coder_rung.py` into `coder_tasks.py` and `coder_adaptive.py` (R6), extracted `ckpt_io.py`, and relocated cross-stack transport/queue/MCP/commercial stress benchmarks out of `symon-27b/` into `tests/benchmarks/` in R14 so `training/` holds model adaptation and model gates only. |
| Recipe tracks (`symon-14b-coder`, `symon-27b`, `symon-322m-instruct`; 18 untrained tracks removed 2026-12-16), `evals/`, `registry.json`, `sync_artifacts.sh`, `test_all.py`, `Makefile`, `docs/` | L2 Recipes, L4 Evals & L8 Tests | AI Training | `compliant` | Declarative `recipe.json` configs referencing `engine/training/` plus unified `test_all.py` and SHA-256 verified `sync_artifacts.sh`. *(Monitor `training/docs/build_visual_guide_pdf.py` `1,188`L doc generator as pure doc tooling.)* |
| `training/**/{checkpoints,exports,runs,data}/` | Binary Artifacts / Shards | Storage / MinIO | `exempt_with_justification` | Multi-GB checkpoints, GGUFs, and tokenized parquet shards mirrored via MinIO/SymonCloud (`gitignored`). |

---

## 6. Platform, Scripts, Tests, Docs & Customizations

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`platform/skills/`](../platform/skills/), [`platform/agents/`](../platform/agents/), [`platform/factory/`](../platform/factory/), `platform/{linux,mcp,mobile}/` | L2 Governance & L5 Scaffolding | Platform / Architecture | `compliant` | Reconciled generators (`sync_skills.py`, `sync_agents.py`), separated internal vs public MCP configs, schema-validated manifests (`engineering_preflight.py`). |
| [`platform/registry/build_platform_catalog.py`](../platform/registry/build_platform_catalog.py) (`333`L) & [`capabilities_seed.json`](../platform/registry/capabilities_seed.json) | L2 Registry Generator | Platform Engineering | `compliant` | Separated 115 static capability seed records into declarative JSON (`capabilities_seed.json`) from host binary/pip probing and `--check` validation in R8 (`3f75e60`). |
| [`scripts/`](../scripts/) (`start_stack.sh`, `deploy-react-flask.sh`, `snapshot-prior-release.sh`, `rollback-react-flask.sh`, `test-preflight.sh`, `symoncloud_storage.sh`, `install_ios_portfolio.sh`, `engineering_preflight.py`, `lib/`, `symon-*/`) | L1 Launchers & L8 Deploy | DevOps / Platform | `compliant` | Deploy and snapshot scripts updated in R8 (`3f75e60`) to sync `shared/`, `engine/api/routes/`, `dependencies.py`, `schemas.py`, and all `hooks/*.py` modules safely with trainer isolation preflight (`23/23` tests passing). |
| [`scripts/symon_watchdog.py`](../scripts/symon_watchdog.py) (`931`L), [`symon_app_factory.py`](../scripts/symon_app_factory.py) (`883`L), [`symon_mining_rd.py`](../scripts/symon_mining_rd.py) (`616`L) | L5 Daemons & L8 Tooling | Automation / Infra | `requires_refinement` | Autonomous scheduler/daemon scripts bundle lock management, queueing, reporting, and domain logic; left untouched while scheduled daemons run and slated for incremental worker split (`scripts/gdrive_dedup/` retired cleanly to Git history). |
| [`tests/`](../tests/) (`_browser_harness.py`, `apps/`, `benchmarks/`, `test_graphite_browser_checks.py`, `test_site_navigation_and_minio.py`, `test_commercial_quality_audit.py`, `40+` modules) | L8 Verification & Benchmarks | QA / Testing | `compliant` (`_browser_harness.py`, `apps/`, `benchmarks/`); `requires_refinement` (`test_site_navigation_and_minio.py` length) | Consolidated browser harness (R8), fixed `hooks` package cache isolation in `test_mcp_authorization.py` (R13), centralized cross-stack benchmarks under `tests/benchmarks/` (R14), and centralized 8 integrated first-party app suites under `tests/apps/` (R19). |
| [`docs/`](../docs/) (`ARCHITECTURE.md`, `ARCHITECTURAL-COVERAGE-REGISTER.md`, `CAPABILITY-REGISTRY.json`, `EXECUTIVE-DASHBOARD.md`, `SKILL-REGISTRY.md`, `AGENT-REGISTRY.md`, `{ravencalc,training,learning}/README.md`, `mining/`, `SYMONFLEX/`) | L2 Documentation | Technical Docs | `requires_refinement` | Canonical specs, domain guides (`docs/{ravencalc,training,learning}/`), and registries are clear, while historical point-in-time reports still live in root `docs/` for gradual archive triage. |
| [`.agents/rules/{architecture,git-checkpoints}.md`](../.agents/rules/architecture.md), [`.agents/skills/{symoneural-architecture,symoneural-progressive-development}/`](../.agents/skills/symoneural-architecture/SKILL.md), `symoncloud-storage/`, `.agents/agents/`, `.agents/skills.json` | L2 Agent Governance | Architecture / Platform | `compliant` | Always-on workspace rules (`trigger: always_on`), functional ownership over initiative grouping (`R11` `77c1554`), progressive architecture & checkpoint skills, reconciled symlinks. |
| `.agents/skills/{stripe-*,connect-*,metronome}/` | Vendor Skills | Third-Party Stripe | `exempt_with_justification` | External vendor-distributed skill packs preserved unmodified. |
| `.venv/`, `.deploy-backup/`, `.worktrees/{app-factory,dev-apps,mining-systems}/`, `.git/` | Env / Backups / Sandboxes | Runtime / VCS | `exempt_with_justification` | Virtual environment, rollback snapshots, and isolated parallel worktrees managed outside primary source layout. |

---

## 7. Temporary Scaffolding Tracker

Any temporary compatibility shim, dual-route alias, fallback adapter, or transitional copy added during refactoring MUST appear below until removed:

| ID | Location | Tag Owner | Purpose & Exit Criteria | Status |
| :--- | :--- | :--- | :--- | :--- |
| `TS-01` | [`engine/api/hooks/cpp_openweight.py`](../engine/api/hooks/cpp_openweight.py) (`# TEMP-SCAFFOLD` L27, L407, L415) | Inference / API | Legacy `/v1/completions` fallback alongside `chat_completions` kept solely for synthetic mock tests (`SYMON_CPP_CHAT_API=completions`). Remove once all mock tests target `/v1/chat/completions`. | Open (tracked) |
| `TS-02` | `engine/api/{config_322m,transformer_322m}.py` (removed) | Model Runtime | Reconciled onto canonical [`engine/training/transformer_torch/`](../engine/training/transformer_torch/) and deleted duplicates (`090dca5`, completed R18). | Closed (`090dca5`) |
| `TS-03` | `portal/stdio_bridge.py` *(removed)* | Shared IPC | Temporary compatibility wrapper delegating to [`shared/ipc/`](../shared/ipc/). Removed after confirming zero callers and migrating `deploy-react-flask.sh` & `snapshot-prior-release.sh`. | Closed |

*(New refactors introducing temporary code must tag `# TEMP-SCAFFOLD(owner=<role>, exit=<condition>)` in source and register here before PR/merge.)*

---

## 8. Authoritative Architectural Ownership Matrix

| Architectural Responsibility | Authoritative Permanent Home | Must Own | Must NOT Own |
| :--- | :--- | :--- | :--- |
| **Root Ops & Service Init** | [`Makefile`](../Makefile), [`systemd/`](../systemd/), [`scripts/start_stack.sh`](../scripts/start_stack.sh) | Process launch, env loading (`~/.config/symon`), port binding, disk/trainer preflight | Domain business logic or API request serialization |
| **Shared Machine-Local IPC & Storage Primitives** | [`shared/ipc/`](../shared/ipc/), [`shared/storage/`](../shared/storage/) (below `engine`, `portal`, `bridges`) | `StdioAsgiProxyClient`, `StdioMcpProxyClient`, `UdsAsgiProxyClient`, `_UnixHttpConnection`, `local_transport.json` state, external MinIO CLI (`minio_cli.py`) | FastAPI route definitions, Flask views, auth policy, AGPL code, or Stripe/inference secrets |
| **Engine Composition Root & API** | [`engine/api/app.py`](../engine/api/app.py) + `engine/api/routes/*.py` + `dependencies.py` + `schemas.py` | Lifespan wiring, CORS/CSRF middleware, `Depends` guards, typed request/response contracts, router mounting | Inline domain workflows, raw SQLite migrations, or imports from `portal/` or `bridges/` |
| **Shared Services & Persistence** | `engine/api/hooks/` (`services/` + repositories) | Identity/sessions (`auth`), atomic wallet & Stripe webhooks (`billing`), Open MCP gateway/orchestrator, feedback inbox, IDE/Dot/GPU orchestration, WAL backups | HTTP framework coupling (`FastAPI`/`Request` objects) or HTML/UI rendering |
| **First-Party Domain Apps & Compute** | [`engine/app/`](../engine/app/) + [`first_party_registry.py`](../engine/app/first_party_registry.py) | Symbolic calc/plot (`ravencalc`), image cutout/SVG (`sigils`), media streaming (`streamer`, `live`), `mining`, `remix`, `voice`, tool adapters | Sibling app cross-imports or duplicated user auth/wallet DB code |
| **AI/ML Architectures & Training** | [`engine/training/`](../engine/training/), [`engine/learning/`](../engine/learning/) & [`training/`](../training/) tracks | Single canonical PyTorch architecture definitions (`transformer_torch/{config_322m,transformer_322m}.py`), training loops, live learning (`engine/learning/`), datasets, recipes, evals, GGUF export (`training/`) | Duplicate copies in `engine/api/`; ad-hoc HTTP proxy helpers; `engines/` dirs under `training/` |
| **External MCPs & Client SDKs** | [`bridges/`](../bridges/) (`mcp-inputs/`, `mcp-outputs/`, `sdks/`) | External/local MCP servers, JSON-RPC adapters, typed client SDKs (`rs`, `python`, `ts`, `swift`) | Re-reaching into `engine/` SQLite files or `portal/` UI modules |
| **Portal Proxy & Frontend** | [`portal/flask_app.py`](../portal/flask_app.py), [`portal/web/src/`](../portal/web/src/), [`portal/app/`](../portal/app/) | Security headers, SPA delivery, shared-IPC proxying, UI state hooks, components, CSS partials, native Swift/Kotlin shells | Backend business/pricing calculation, dead duplicate parsers, or `engine/` Python imports |
| **Verification & Governance** | [`tests/`](../tests/) (incl. `tests/benchmarks/`), [`platform/`](../platform/), [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](ARCHITECTURAL-COVERAGE-REGISTER.md) | Shared browser/API test harnesses, cross-stack transport/queue/MCP benchmarks, capability/agent/skill generators, architectural invariants | Live customer data mutation or weakened test assertions |

---

## 9. Contract-Preserving Root-Outward Migration Order (R0–R22)

1. **R0 — Governance Foundation (`971740b`, `44db2f0`):** Created `symoneural-progressive-development` skill, `git-checkpoints.md` rule, and Sections 8–9 ownership/migration register.
2. **R1 — Shared IPC Extraction (`d06081d`):** Extracted `shared/ipc/`, eliminated `engine/api/webhook_edge.py -> portal.stdio_bridge`, migrated `portal/flask_app.py`, `bridges/sdks/python/`, and `symon-mcp/hooks/api_hook.py`, shrank `portal/stdio_bridge.py` (`TS-03`).
3. **R2 — Single Source of 322M Model Truth (`090dca5`):** Unified `config_322m.py` & `transformer_322m.py` onto `training/engines/transformer_torch/`, updated `model_hook.py`, removed `engine/api/{config_322m,transformer_322m}.py` (closing `TS-02`).
4. **R3 — API Dependencies, Schemas & Router Decomposition (`6e88990`, `23dcf50`, `3cf4f7b`):** Carved `engine/api/schemas.py`, `dependencies.py`, unified `_ChatBillingSession`, and 7 domain `APIRouter` modules under `engine/api/routes/`, reducing `app.py` (`4,365`L -> `329`L).
5. **R4 — Hooks/Services Separation (`904032c`, `37d8a96`, `c43e2e8`):** Split `open_mcp_{security,catalog,selection}.py` (`TS-01` annotated), `stripe_adapter.py`, `auth_crypto.py`, `auth_schema.py`, and `training_{catalog,discovery,preflight}.py`.
6. **R5 — First-Party App & Bridge Refinement (`2922805`, `c70b1ad`):** Extracted `engine/app/sigils/pipeline.py`, `engine/app/streamer/{codecs,hls_crypto}.py`, and migrated `symon-mcp/hooks/cpp_hook.py` onto `shared.ipc`.
7. **R6 — Training Track & Eval Consolidation (`c09fd80`):** Extracted `training/symon-27b/bench_client.py` onto `shared.ipc`, decomposed `run_coder_rung.py` into `coder_{tasks,adaptive}.py`, and extracted `training/engines/transformer_torch/ckpt_io.py`.
8. **R7 — Frontend Pages, Components & CSS Partials (`88dd2ca`):** Split `apple-dark.css` into 6 CSS partials, decomposed `RichMessageRenderer`/`ChatModals`/`Admin*Tabs`/`chatStorage.js`/`formatters.js`, removed dead parser in `SymonChatPage.jsx`, rebuilt Vite `dist`.
9. **R8 — Platform, Scripts & Test Harness Hygiene (`3f75e60`):** Externalized `platform/registry/capabilities_seed.json`, updated `deploy-react-flask.sh` / `snapshot-prior-release.sh` to sync `shared/` and `engine/api/` subpackages, extracted `tests/_browser_harness.py`.
10. **R9 — Register Reconciliation & Test Isolation (`bbf1c21`, `3e09ef9`):** Reconciled Sections 2–9 of this register against post-R8 files, fixed `SYMON_REQUIRE_AUTH` test isolation across combined `unittest` runs, and executed full regression, governance, preflight, and training checks.
11. **R10 — Chat/Media Router Decomposition (`73a23f7`):** Decomposed `engine/api/routes/chat_and_media.py` (`1,022`L -> `210`L) into `chat_helpers.py` (`191`L), `chat_media_bridge.py` (`265`L), and `chat_backends.py` (`421`L), and restored `ChatMessage`, `_content_to_text`, and `_format_messages` facade exports on `engine/api/app.py` (`331`L).
12. **R11 — Functional Ownership Codification (`77c1554`):** Codified functional ownership over feature/initiative grouping, all 11 root directory responsibilities + `.worktrees/`, and justified independent boundaries across `.agents/rules/architecture.md`, `symoneural-architecture`, `symoneural-progressive-development`, and `AGENTS.md`.
13. **R12 — Frontend Functional Cleanup & Partial Rename (`06d4fbd`):** Removed dead initiative UI components (`ArenaShowcase.jsx`, `arenaResults.js`, `CommercialInquiryModal.jsx`) and renamed `portal/web/src/styles/part-01..06-*.css` to UI-domain names (`01`..`06`) while updating `apple-dark.css` and verifying isolated Vite production bundle compilation.
14. **R13 — Shared MinIO Helper Extraction (`c01489f`):** Extracted duplicated `minio_hook.py` subprocess logic from `engine/api/hooks/` and `bridges/mcp-outputs/symon-mcp/hooks/` into zone-neutral `shared/storage/minio_cli.py`, retained thin contract wrappers, and fixed `hooks` package cache leakage in `tests/test_mcp_authorization.py`.
15. **R14 — Cross-Stack Benchmark Relocation & Feature-First Audit Closure (`44db2f0` / `211212f`):** Relocated cross-stack server/transport/SDK/queue/MCP/commercial stress benchmarks + `bench_client.py` + JSON reports out of `training/symon-27b/` into `tests/benchmarks/`, updated docs/tests, and recorded the repository-wide root/boundary/feature-first audit below.
16. **R15 — Branch Integration & Hygiene Hardening (`b3e83d0`, `e6205e0`, `1b486aa`):** Integrated `arch/progressive-reconciliation`, `dev/mining-systems`, and `dev/app-factory` via `--no-ff` merges onto `integration/reconciliation-2026-12`; hardened `.gitignore` and tracked all approved `.agents/skills/*`; unified `AGENTS.md`/`CLAUDE.md`/`GEMINI.md` governance and global references; extracted `shared/design/tokens.py`, consolidated 100 `scripts/symon-*` wrappers into `scripts/symon_model_ops.sh`, registered `firmware/`, and removed stale `learn_by_*` labels.
17. **R16 — Superseded Implementation Retirement (`c0106ee`):** Retired `TS-03` (`portal/stdio_bridge.py`), `scripts/gdrive_dedup/`, and `bridges/sdks/experimental/` into Git history while keeping core Rust/Python/TypeScript/Swift SDKs and portfolio products intact and worktree-portable.
18. **R17 — Verified MinIO Recovery Tooling & Unified Storage Overview (`84c04b4`, `671bb2f`):** Built non-destructive protected-copy SHA-256 verification (`shared/storage/minio_recovery.py`, `scripts/recover_minio_artifacts.sh`, `docs/MINIO-RECOVERY-PROCEDURE.md`) establishing `55/55` stranded + `23/23` local weight parity (`0` conflicts), and unified authoritative multi-tier storage reporting (`telemetry_hook.storage_overview`) across backend routes, React Admin/Portal UI, Swift `SymonKit`/`SymonControl`, and Android `SymonTV`.
19. **R18 — Zero `CLAUDE.md`, Mariya 9-Step Methodology & `engine/{training,learning}` Separation (`eb23078`, `34c9279`):** Removed project `CLAUDE.md` cleanly (`~/.claude/CLAUDE.md` delegates globally to `AGENTS.md`), codified Mariya's 9-step progressive cycle + 10-domain examples, retired `training/engines/`, moved all 6 neural engine families into `engine/training/`, moved continual learning (`live_teach.py`, `capacity_monitor.py`, `modalities/`) into `engine/learning/`, and moved shared visual cores to `training/cores/`.
20. **R19 — Pure Domain `engine/app/`, Centralized `engine/api/routes/` & `tests/apps/` (`1ba9dab`):** Removed HTTP routing and integrated test files from `engine/app/{ravencalc,sigils,streamer,streamer/guide,live,mining,voice}`, extracted 8 HTTP router modules (`apps.py` + app routers) into `engine/api/routes/`, replaced mutable RavenCalc guard globals with `make_ravencalc_guard(rt)` dependency injection, moved 8 app test suites into `tests/apps/`, and preserved standalone `engine/app/remix/`.
21. **R20 — Canonical `engine.api.app` Composition Entrypoint (`28be935`):** Added `engine/api/__init__.py`, deleted `_API_DIR` sys.path injection and `sys.modules["app"]` aliasing in `engine/api/app.py`, canonicalized all 64+ internal/test/benchmark callers onto explicit `engine.api.*` package imports, and updated `uvicorn`/`stdio_server.py`/`shared/ipc/uds_proxy.py` entrypoints.
22. **R21 — Canonical `/calculate/` RavenCalc Route & `App.jsx` Bugfix (`bd74e2a`):** Promoted `/calculate/` in `portal/flask_app.py` (`MOUNT_PREFIXES` + `REACT_MOUNT_PATHS`), added `301` legacy redirects for `/ravencalc` & `/ravencalc/` preserving query strings (keeping `/api/ravencalc/*` APIs intact), removed misplaced JSX inside `App.jsx` `useEffect` restoring `RavenCalc — SyMoNeuRaL` page titles, updated frontend/app registry links, added `docs/ravencalc/README.md`, and verified live Chromium mobile/desktop flows.
23. **R22 — Single Root `AGENTS.md` Governance (`GEMINI.md` Removal) & Full-Stack AI Server Eval Assignment:** Removed `GEMINI.md` alongside `CLAUDE.md` after verifying native `AGENTS.md` + `.agents/{rules,skills}` discovery across live Antigravity subagents, tightened `tests/test_architecture_governance.py` (`test_04`/`test_05`), and added [`training/evals/symon_fullstack_ai_server_assignment.md`](../training/evals/symon_fullstack_ai_server_assignment.md).
24. **R23 — Stale-Item Purge (2026-12-16, Garrett's 2026-12-15 list):** Removed 18 untrained model tracks and their docs, five untrained `engine/training/` architecture families, `symon-trade`, `bridges/sdks/experimental`, `shared/serving_coordinator.py`, unbuilt native apps (SymonTV Android source, SymonSays, SymoNeuralTVRestream, FieldSnap, Linux SymonOAuth overlay), out-of-date systemd templates and Caddy snippet, one-time scripts, and plans/roadmaps. Kept as real dependencies: `engine/api/migrations/`, `scripts/verify_fresh_holdout_no_overlap.py`, `scripts/render_browser_gateway.py`. All recoverable via Git history.

---

## 10. Root-Level Directory Responsibilities, Independent Boundaries & Feature-First Audit

Every tracked root-level directory (`12` total) plus `.worktrees/` has a single functional role under [`.agents/rules/architecture.md`](../.agents/rules/architecture.md) Section 3:

| Root Directory | Functional Responsibility | Independent Exceptions Preserved |
| :--- | :--- | :--- |
| `.agents/` | Rules, methodology skills, references, Git checkpoint policy | Third-party Stripe vendor skill packs |
| `shared/` | Zone-neutral IPC (`shared/ipc/`), design token loader (`shared/design/`), and storage CLI (`shared/storage/`) primitives | — |
| `engine/` | Execution API/routes/hooks (`engine/api/`), integrated apps (`engine/app/`), ML/DL model engines (`engine/training/`), interactive learning (`engine/learning/`), CUDA runtime (`engine/cpp/`), storage config (`engine/storage/`) | Upstream `engine/cpp/src/llama.cpp/`, standalone-packaged `engine/app/remix/` |
| `portal/` | Flask gateway (`portal/flask_app.py`), React web client (`portal/web/`), design tokens (`portal/design/`) | Native Apple apps (`portal/app/apple/*`) |
| `bridges/` | MCP servers (`bridges/mcp-inputs/`, `bridges/mcp-outputs/`) and client SDKs | Standalone SDK packages (`bridges/sdks/{rs,python,ts,swift}/`) & standalone MCP packages (`symon-{trade,weather}`) |
| `training/` | Datasets, curated track recipes (`symon-*`), cores/checkpoints/evals (`evals/`, `symon-27b/` keeps `finetune_symon27b.py` + `benchmark_symon27b.py`) | Historical commissioning PDFs/receipts (`training/docs/`) referenced cleanly by `PROJECT-MAP.md` |
| `platform/` | Capability catalog, App Factory templates (`platform/factory/`), domain skills & agents | — |
| `scripts/` | Unified model CLI (`scripts/symon_model_ops.sh`), coder ladder (`scripts/training/symon-14b-coder-ladder/`), deploy/rollback, host hardening, storage sync | — |
| `tests/` | Unit, contract, E2E browser, governance, and cross-stack benchmarks (`tests/benchmarks/`) | — |
| `docs/` | Canonical architectural coverage ledger, executive dashboard, and specs | — |
| `systemd/` | Host unit files, env wrappers, hardening drop-ins | — |
| `firmware/` | Embedded C/DTS/U-Boot/Yocto mining OS (`firmware/symon-mining-os/`) under dual-license rules | Independent embedded BSP target |
| `.worktrees/` | Gitignored ephemeral parallel dev checkouts | Exempt sandbox isolation |

**Feature-First Audit Disposition Summary:**
- **Resolved (`R12`–`R21`):** Wave-named CSS partials (`part-01`..`06`) -> UI-domain modules (`01`..`06`); dead initiative components (`ArenaShowcase`, `CommercialInquiryModal`, `arenaResults`) deleted; duplicated `minio_hook.py` unified into `shared/storage/minio_cli.py`; cross-stack transport/queue/MCP/commercial stress benchmarks moved from `training/symon-27b/` to `tests/benchmarks/`; `scripts/symon-*/` (`20` model wrapper dirs) consolidated into `scripts/symon_model_ops.sh`; `training/engines/` retired into `engine/training/` + `engine/learning/`; integrated `engine/app/` routers and tests centralized into `engine/api/routes/` + `tests/apps/`; `sys.modules["app"]` aliasing eliminated (`engine.api.app`); `/calculate/` canonicalized for RavenCalc.
- **Intentionally Retained / Compatibility-Wrapped:** `portal/app/apple/*`, `SymonTV/`, `bridges/sdks/*`, `symon-{trade,weather}`, `engine/app/remix/`, and `engine/cpp/src/llama.cpp/` (justified independent build/packaging/license boundaries); `engine/app/{live,mining,ravencalc,sigils,streamer,voice}/` (pure domain/engine packages under `engine/app/`); `training/docs/` (historical commissioning receipts/PDFs linked from `PROJECT-MAP.md`).
