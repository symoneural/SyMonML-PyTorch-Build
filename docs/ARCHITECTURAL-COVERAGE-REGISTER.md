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
| [`AGENTS.md`](../AGENTS.md) / [`GEMINI.md`](../GEMINI.md) | L2 Config & Governance | Engineering Governance | `compliant` | Single root instructions (`GEMINI.md` symlinked to `AGENTS.md` — zero divergence); Section 5 reconciles with `.agents/rules/architecture.md`. |
| [`PROJECT-MAP.md`](../PROJECT-MAP.md), `README.md`, `RELEASE-NOTES.md` | L2 Docs & Entry | Technical Docs | `compliant` | Verified operational runbook & project map grounded in on-disk paths and receipts. |
| [`systemd/`](../systemd/) (`symonstack.service`, `symonstack.service.d/`, `symon-app-factory.*`, `symon-mining-rd.*`) | L1 Init & L8 Deploy | DevOps / Infra | `compliant` | Clean user-systemd units with `.template` hardening drop-ins; secrets loaded out-of-tree from `~/.config/symon/`. |

---

## 2. Engine Zone (`engine/`)

### 2.1 `engine/api/` (FastAPI Engine Core, Hooks & Adapters)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| `shared/ipc/` (`__init__.py` `52`L, `transport_state.py` `102`L, `stdio_proxy.py` `365`L, `uds_proxy.py` `224`L, `http_supervisor.py` `107`L) | L3 Transport IPC | Core / Shared IPC | `compliant` | Zone-neutral machine-local IPC layer extracted in R1 (`d06081d`), consumed by `portal`, `engine`, `bridges`, and `training/symon-27b/` with zero upward zone coupling. |
| [`engine/api/app.py`](../engine/api/app.py) (`331`L), `schemas.py` (`285`L), `dependencies.py` (`427`L), `routes/` (`__init__.py` + 7 routers + 3 chat helpers: `auth_and_access.py`, `billing_and_feedback.py`, `dot_and_ide.py`, `system_and_models.py`, `mcp_and_inputs.py`, `training_and_ops.py`, `chat_and_media.py` `210`L, `chat_helpers.py` `191`L, `chat_media_bridge.py` `265`L, `chat_backends.py` `421`L) | L1 Root & L3 API | Backend API | `compliant` | Decomposed from `4,365`L monolith into thin `331`L composition root, boundary schemas, `Depends` guards, unified `_ChatBillingSession`, 7 `APIRouter` modules (R3: `6e88990`, `23dcf50`, `3cf4f7b`), and modularized chat helpers/media/backends (R10), restoring `ChatMessage`, `_content_to_text`, and `_format_messages` facade exports in `app.py`. |
| [`engine/api/webhook_edge.py`](../engine/api/webhook_edge.py) (`85`L) | L3 API & L5 Service | Backend API | `compliant` | Delegates local loopback IPC strictly through `shared.ipc` (R1 `d06081d`), removing illegal `engine -> portal` import. |
| `engine/api/stdio_server.py`, `inputs/`, `outputs/`, `set_password.py`, `run_api.sh`, `stripe_setup.sh`, `requirements.txt`, `PORT` | L1 Init, L3 IPC & L5 Service | Backend API | `compliant` | Compact transport/CLI wrappers and declarative provider registries (`inputs/`, `outputs/`). |
| [`engine/api/hooks/`](../engine/api/hooks/) (`training_hook.py` `551`L + `training_{catalog,discovery,preflight}.py`; `stripe_adapter.py` `320`L; `auth_crypto.py` `66`L + `auth_schema.py` `228`L; `open_mcp_{security,catalog,selection}.py`) | L3/L4 Engine & L5 Service | Backend / AI Infra | `compliant` | Extracted cohesive training catalog/discovery/preflight modules (R4c `c43e2e8`), Stripe REST client (`stripe_adapter.py`, R4b), auth crypto/migrations (R4b), and Open MCP security/catalog/selection layers (R4a). |
| [`engine/api/hooks/billing_hook.py`](../engine/api/hooks/billing_hook.py) (`1,360`L), `auth_hook.py` (`1,003`L), `connector_hook.py` (`880`L), `open_mcp_gateway.py` (`718`L), `open_mcp_orchestrator.py` (`296`L), `ide_hook.py` (`692`L), `dot_hook.py` (`554`L), `feedback_hook.py` (`531`L) | L5 Service & L6 Persistence | Backend API | `requires_refinement` | External HTTP/crypto/catalog adapters were extracted in R4, while core SQLite persistence queries and workflow state remain co-located in hook classes for incremental SQLite repository separation later. |
| [`engine/api/hooks/cpp_openweight.py`](../engine/api/hooks/cpp_openweight.py) (`416`L), `cpp_hook.py` (`323`L), `cpp_stdio_client.py` (`293`L), `chat_guard.py`, `queue_guard.py`, `gpu_changer.py`, `backup_hook.py`, `telemetry_hook.py`, `model_hook.py`, `teach_hook.py`, `minio_hook.py`, `mcp_stdio_client.py`, `transport_switch.py`, `context_json.py` | L4 Inference & L6 Adapter | Inference / Runtime / Infra | `compliant` | Cohesive single-purpose modules wrapping native `symon-stdio`, stop-tag guards, VRAM leasing, SQLite hot backup, MinIO sync, canonical `training.engines.transformer_torch` loader (`R2`), and transport switching (`shared.ipc`). *(`TS-01` fallback in `cpp_openweight.py` tracked in Section 7.)* |
| `engine/api/data/` (live SQLite WALs, `symon-api.sock`, backups, runtime JSONs, IDE attachments, training logs) | Zone 0 Runtime Data | Production Ops | `exempt_with_justification` | Live customer/production data (`Zone 0`). Gitignored; touched solely via verified APIs and online `backup_hook.py` snapshots. |

### 2.2 `engine/app/` (First-Party Capabilities & Domain Apps)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`engine/app/__init__.py`](../engine/app/__init__.py) & [`engine/app/first_party_registry.py`](../engine/app/first_party_registry.py) | L5 App Registry | Chief Architect / Apps | `compliant` | Clean declarative FastAPI router mount (`register_app_routers`) and unified first-party tool/card registry (`FirstPartyAppSpec`). |
| [`engine/app/ravencalc/`](../engine/app/ravencalc/) (`ravencalc.py`, `symbolic.py`, `steps.py`, `plotter.py`, `routes.py`, `test_*.py`) | L4 Symbolic Engine & L5 App | App Engineering | `compliant` | Textbook modular domain separation: SymPy isolated inside `symbolic.py`, declarative `OPERATIONS` table, dedicated `plotter.py` & `steps.py`, thin Flask/FastAPI-agnostic routes with dependency injection for auth/billing guards. |
| [`engine/app/sigils/`](../engine/app/sigils/) (`routes.py` `646`L, `pipeline.py` `91`L, `matte.py`, `render.py`, `png.py`, `listen.py`, `upload.py`, `cutout_worker.py`, `segment.py`, `test_sigils.py`) | L4 Vision/SVG & L5 App | Imager / Sigils | `compliant` | Rendering, matte extraction, PNG encoding, and synchronous/async render pipeline (`pipeline.py` extracted in R5 `2922805`) are cleanly decoupled from HTTP/SSE routing (`routes.py`). |
| [`engine/app/streamer/`](../engine/app/streamer/) (`sessions.py` `970`L, `codecs.py` `157`L, `hls_crypto.py` `81`L, `guide/`, `safefetch.py`, `routes.py`, `epg.py`, `m3u.py`, `xtream.py`, `test_*.py`) | L4 Media & L5 App | SymonTV / Streamer | `compliant` | M3U/Xtream/EPG/SSRF parsers, ffmpeg/nvenc command builders (`codecs.py`), and AES-128 HLS segment crypto (`hls_crypto.py`) extracted cleanly in R5 (`2922805`). *(Monitor `sessions.py` `970`L for future store/runner split as streaming features grow.)* |
| [`engine/app/live/`](../engine/app/live/) (`obs.py`, `hls.py`, `routes.py`, `verify_bridge.py`, `tests/`) | L5 App | Media / Live | `compliant` | Clear separation across OBS control, HLS manifest handling, routes, and standalone verification tests. |
| [`engine/app/mining/`](../engine/app/mining/) (`adapters.py`, `fleet.py`, `profitability.py`, `devfee.py`, `routes.py`) | L5 App | Mining Systems | `compliant` | Focused modules splitting hardware adapters, fleet state, profitability modeling, opt-in fee calculation, and HTTP routing. |
| [`engine/app/remix/`](../engine/app/remix/) (`symoneural_dj/`, `routes.py`, `tests/`, `THIRD-PARTY-LICENSES.md`) | L5 App | Audio / Remix | `compliant` | Self-contained package layout with explicit third-party license ledger (`certifi` MPL-2.0 isolation verified) and test suite. |
| [`engine/app/voice/`](../engine/app/voice/) (`asr.py`, `tts.py`, `routes.py`, `test_voice.py`) | L4 Voice & L5 App | Voice Team | `compliant` | Clean split between ASR, TTS, FastAPI routes, and unit tests. |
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
| [`portal/flask_app.py`](../portal/flask_app.py), `run_portal.sh`, `PORT`, `requirements-flask.txt`, `caddy_symontraining.caddy` | L1 Root & L3 Proxy | Portal / Edge | `compliant` | Serves built SPA with security headers and proxies `/api/*` & `/v1/*` cleanly over UDS/stdio/HTTP with zero `engine` Python imports. |
| [`portal/stdio_bridge.py`](../portal/stdio_bridge.py) (`59` lines) | L3 Compatibility Shim | Portal / Shared IPC | `requires_refinement` (`TEMP-SCAFFOLD` `TS-03`) | Reduced in R1 (`d06081d`) to a thin re-export wrapper over `shared.ipc`; `flask_app.py`, `engine/`, `bridges/`, and `training/` no longer depend on it directly. Remove once external scripts finish migrating onto `shared.ipc`. |
| [`portal/design/symon-design-tokens.json`](../portal/design/symon-design-tokens.json) | L2 Config & L7 Tokens | Frontend / Apple UI | `compliant` | Single cross-platform token specification shared cleanly across React CSS variables and `SymonDesignTokens.swift`. |
| `portal/web/src/{apps,data,nav,utils,assets}/`, `utils/{chatStorage.js,formatters.js}`, `main.jsx`, `App.jsx`, `LandingPage.jsx`, `GalleryPage.jsx`, `LearnPage.jsx`, `RavenCalcPage.jsx`, `NotFoundPage.jsx`, `PortalPage.jsx` (`882`L) | L7 Frontend Web | Frontend / UX | `compliant` | Declarative routing (`destinations.js`), reusable app card registry (`apps/registry.js`), shared storage/formatting utilities (`chatStorage.js`, `formatters.js`), thin route pages. |
| [`portal/web/src/pages/SymonChatPage.jsx`](../portal/web/src/pages/SymonChatPage.jsx) (`2,446`L) & [`AdministrationPage.jsx`](../portal/web/src/pages/AdministrationPage.jsx) (`1,678`L) | L7 Frontend Page & State | Frontend / UX | `requires_refinement` | Dead inline parser removed, `ChatModals`, `chatStorage.js`, `AdminModelsTab`, `AdminFeedbackTab`, `AdminMinioTab`, and `AdminModals` extracted in R7 (`88dd2ca`); full controller hook extraction (`useChatSession`, `useAdminConsole`) remains queued incrementally. |
| [`portal/web/src/components/`](../portal/web/src/components/) (`RichMessageRenderer.jsx` `547`L + `RichCodeBlock.jsx` `280`L + `ChatMessageCards.jsx` `122`L, `ChatModals.jsx` `180`L, `Admin{ModelsTab,FeedbackTab,MinioTab,Modals}.jsx`, plus `TrainingStudio.jsx`, `PluginPickerDialog.jsx`, `RavenCalcWidget.jsx`, etc.) | L7 Frontend UI | Frontend / UX | `compliant` (`Rich*`, `ChatModals`, `Admin*`); `requires_refinement` (`TrainingStudio`, `PluginPickerDialog`) | Rich markdown/code/card widgets and modal dialogs decomposed cleanly in R7 (`88dd2ca`); keep `TrainingStudio.jsx` and `PluginPickerDialog.jsx` modularized as new controls grow. |
| [`portal/web/src/styles/apple-dark.css`](../portal/web/src/styles/apple-dark.css) (`7`L entrypoint + `part-01`..`part-06` totaling `5,422`L) & `theme.css` | L7 Styling | Frontend / UX | `compliant` | Split cleanly in R7 (`88dd2ca`) into 6 ordered domain CSS partials (`base-and-landing`, `symonchat-shell`, `responsive-and-appshell`, `training-and-arena`, `unified-chat-and-lounge`, `suggest-and-hig`) bundled via Vite. |
| `portal/web/{node_modules,dist}/`, `portal/web/public/gallery/` | L2 Vendor / L8 Build / Assets | Toolchain / Static | `exempt_with_justification` (`node_modules`, `dist`); `compliant` (`public/gallery`) | `node_modules/` and Vite `dist/` are third-party/generated outputs; `public/gallery/` holds approved static brand samples. |

### 3.2 Native Client Apps (`portal/app/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`portal/app/apple/SymonKit/`](../portal/app/apple/SymonKit/) (`SymonKit` + `SymonInference` + `SymonKitTests`) | L5 Shared Lib & L7 Native | Apple App Eng | `compliant` | Well-layered Swift 6 library (`SymonEndpoints`, `SymonDesignTokens`, `SymonTransport`, `SymonModels`, `SymonAPIClient`, `SymonAdminClient`, `SymonInference`, `9/9` unit tests passing); keep `SymonAdminModels.swift` (`707`L) split cleanly as admin models expand. |
| [`portal/app/apple/RavenCalc/`](../portal/app/apple/RavenCalc/), `SymonControl/`, `Symoneural/`, `SymonSays/`, `SymoNeuralTVRestream/` | L7 Native Apps | Apple App Eng | `compliant` | Each app binds cleanly over `SymonKit` HTTP/SSE contracts with zero engine/weight vendoring and Linux `xtool` parity (`README.md`). |
| [`portal/app/android/SymonTV/`](../portal/app/android/SymonTV/) (`app/src/main/kotlin/...`, `test/kotlin/...`) | L7 Native Android TV | Android App Eng | `compliant` | Clean MVVM package split (`data/`, `model/`, `ui/main/`, `ui/theme/`) + unit tests (`SymonTvParserTest.kt`). Align `Theme/Color.kt` tokens incrementally with `symon-design-tokens.json`; `.gradle/`, `.kotlin/`, `build/` are `exempt_with_justification`. |

---

## 4. Bridges Zone (`bridges/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`bridges/mcp-inputs/symon-public-intel/`](../bridges/mcp-inputs/symon-public-intel/) | L5 MCP & L6 Adapters | MCP Engineering | `compliant` | Clean vertical decomposition (`common.py`, `providers_general.py`, `providers_code.py`, `providers_science.py`, `providers_media.py`, `stdio_server.py`) with keyless public boundaries. |
| [`bridges/mcp-inputs/symon-trade/`](../bridges/mcp-inputs/symon-trade/) & `symon-weather/` | L5 MCP Servers | MCP Engineering | `compliant` | Domain-packaged standalone MCP servers with dedicated tests and env templates (`server.py` `699`L in `symon-trade` stays readable via client/formatting modules). |
| [`bridges/mcp-outputs/symon-mcp/`](../bridges/mcp-outputs/symon-mcp/) | L3 MCP Output & L5 Service | MCP Engineering | `compliant` | `hooks/api_hook.py` & `hooks/cpp_hook.py` migrated onto neutral `shared.ipc` transport contracts in R1 & R5 (`d06081d`, `2922805`, `c70b1ad`), eliminating direct `engine.api.hooks` & `portal.stdio_bridge` imports. |
| [`bridges/sdks/{python,rs,ts,swift}/`](../bridges/sdks/) | L5 Multi-Lang SDKs | SDK Engineering | `compliant` | Consolidated production SDK targets with dedicated test suites (`rs/target/` build dir is `exempt_with_justification`). |
| `bridges/sdks/experimental/{cpp,go,wasm}/` | Experimental R&D | SDK R&D | `exempt_with_justification` | Explicitly frozen experimental targets kept out of production maintenance per [`bridges/sdks/README.md`](../bridges/sdks/README.md). |

---

## 5. Training Zone (`training/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| `training/engines/{bitnet_158,hybrid_mamba,latent_diffusion,multimodal_omni,vision_cnn}/` | L4 Model Engines | Model Architecture | `compliant` | Six architecture families isolated under `engines/` with declarative `engine.json` contracts and READMEs. |
| [`training/engines/transformer_torch/`](../training/engines/transformer_torch/) (`config_322m.py` `86`L, `transformer_322m.py` `424`L, `train_bin.py` `574`L, `ckpt_io.py` `232`L) | L4 Model Engine | AI Training | `compliant` | Reconciled as single canonical 322M model/config truth in R2 (`090dca5`, closing `TS-02`) and separated `ckpt_io.py` atomic save/load/resume helpers out of `train_bin.py` in R6 (`c09fd80`), keeping zero `shared` imports per `test_all.py`. |
| [`training/symon-27b/`](../training/symon-27b/) (`bench_client.py` `228`L) & [`training/symon-14b-coder/`](../training/symon-14b-coder/) (`run_coder_rung.py` `816`L, `coder_tasks.py` `636`L, `coder_adaptive.py` `356`L) & `symon-322m-instruct/` | L4 Training & Benchmarks | AI Training | `compliant` | Consolidated `symon-27b` transport benchmarks onto `shared.ipc` + `bench_client.py` and decomposed `run_coder_rung.py` (`1,773`L -> `816`L) into `coder_tasks.py` and `coder_adaptive.py` in R6 (`c09fd80`). |
| All 17 recipe tracks (`symon-0.5b-nano`, `symon-2b-bit`, `symon-7b-omni`, `symon-8b-flow`, `symon-12b-vision`, `symon-14b-core`, `symon-14b-think`, `symon-21b-a3.6b-pro`, `symon-{compare,describe,generate,inspect,read,repair,restore,restyle,sticker,upscale}`), `evals/`, `registry.json`, `sync_artifacts.sh`, `test_all.py`, `Makefile`, `docs/` | L2 Recipes, L4 Evals & L8 Tests | AI Training | `compliant` | Declarative `recipe.json` configs referencing shared `engines/` plus unified `test_all.py` and SHA-256 verified `sync_artifacts.sh`. *(Monitor `training/docs/build_visual_guide_pdf.py` `1,188`L doc generator as pure doc tooling.)* |
| `training/**/{checkpoints,exports,runs,data}/` | Binary Artifacts / Shards | Storage / MinIO | `exempt_with_justification` | Multi-GB checkpoints, GGUFs, and tokenized parquet shards mirrored via MinIO/SymonCloud (`gitignored`). |

---

## 6. Platform, Scripts, Tests, Docs & Customizations

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`platform/skills/`](../platform/skills/), [`platform/agents/`](../platform/agents/), [`platform/factory/`](../platform/factory/), `platform/{linux,mcp,mobile}/` | L2 Governance & L5 Scaffolding | Platform / Architecture | `compliant` | Reconciled generators (`sync_skills.py`, `sync_agents.py`), separated internal vs public MCP configs, schema-validated manifests (`engineering_preflight.py`). |
| [`platform/registry/build_platform_catalog.py`](../platform/registry/build_platform_catalog.py) (`333`L) & [`capabilities_seed.json`](../platform/registry/capabilities_seed.json) | L2 Registry Generator | Platform Engineering | `compliant` | Separated 115 static capability seed records into declarative JSON (`capabilities_seed.json`) from host binary/pip probing and `--check` validation in R8 (`3f75e60`). |
| [`scripts/`](../scripts/) (`start_stack.sh`, `deploy-react-flask.sh`, `snapshot-prior-release.sh`, `rollback-react-flask.sh`, `test-preflight.sh`, `symoncloud_storage.sh`, `install_ios_portfolio.sh`, `harden_host.sh`, `engineering_preflight.py`, `lib/`, `symon-*/`) | L1 Launchers & L8 Deploy | DevOps / Platform | `compliant` | Deploy and snapshot scripts updated in R8 (`3f75e60`) to sync `shared/`, `engine/api/routes/`, `dependencies.py`, `schemas.py`, and all `hooks/*.py` modules safely with trainer isolation preflight (`23/23` tests passing). |
| [`scripts/symon_watchdog.py`](../scripts/symon_watchdog.py) (`931`L), [`symon_app_factory.py`](../scripts/symon_app_factory.py) (`883`L), [`symon_mining_rd.py`](../scripts/symon_mining_rd.py) (`616`L), [`scripts/gdrive_dedup/nested_archives.py`](../scripts/gdrive_dedup/nested_archives.py) (`1,133`L) | L5 Daemons & L8 Tooling | Automation / Infra | `requires_refinement` | Autonomous scheduler/daemon scripts bundle lock management, queueing, reporting, and domain logic; left untouched while scheduled daemons run and slated for incremental worker split. |
| [`tests/`](../tests/) (`_browser_harness.py` `259`L + `test_graphite_browser_checks.py` `760`L, `test_site_navigation_and_minio.py` `1,137`L, `test_commercial_quality_audit.py` `554`L, `40+` modules) | L8 Verification | QA / Testing | `compliant` (`_browser_harness.py`); `requires_refinement` (`test_site_navigation_and_minio.py` length) | Consolidated shared Vite build, Chromium CDP launch, `AsyncCDPClient`, HTTP/port utilities into `tests/_browser_harness.py` in R8 (`3f75e60`); multi-area E2E specs remain incrementally splittable by route domain. |
| [`docs/`](../docs/) (`ARCHITECTURE.md`, `ARCHITECTURAL-COVERAGE-REGISTER.md`, `CAPABILITY-REGISTRY.json`, `EXECUTIVE-DASHBOARD.md`, `SKILL-REGISTRY.md`, `AGENT-REGISTRY.md`, `mining/`, `SYMONFLEX/`, historical reports) | L2 Documentation | Technical Docs | `requires_refinement` | Canonical specs/registries are clear, while several overlapping point-in-time reports and worklogs accumulate in root `docs/`; consolidate historical snapshots under dated receipts/archives when editing docs. |
| [`.agents/rules/{architecture,git-checkpoints}.md`](../.agents/rules/architecture.md), [`.agents/skills/{symoneural-architecture,symoneural-progressive-development}/`](../.agents/skills/symoneural-architecture/SKILL.md), `symoncloud-storage/`, `.agents/agents/`, `.agents/skills.json` | L2 Agent Governance | Architecture / Platform | `compliant` | Always-on workspace rules (`trigger: always_on`), progressive architecture & checkpoint skills, reconciled symlinks. |
| `.agents/skills/{stripe-*,connect-*,metronome}/` | Vendor Skills | Third-Party Stripe | `exempt_with_justification` | External vendor-distributed skill packs preserved unmodified. |
| `.venv/`, `.deploy-backup/`, `.worktrees/{app-factory,dev-apps,mining-systems}/`, `.git/` | Env / Backups / Sandboxes | Runtime / VCS | `exempt_with_justification` | Virtual environment, rollback snapshots, and isolated parallel worktrees managed outside primary source layout. |

---

## 7. Temporary Scaffolding Tracker

Any temporary compatibility shim, dual-route alias, fallback adapter, or transitional copy added during refactoring MUST appear below until removed:

| ID | Location | Tag Owner | Purpose & Exit Criteria | Status |
| :--- | :--- | :--- | :--- | :--- |
| `TS-01` | [`engine/api/hooks/cpp_openweight.py`](../engine/api/hooks/cpp_openweight.py) (`# TEMP-SCAFFOLD` L27, L407, L415) | Inference / API | Legacy `/v1/completions` fallback alongside `chat_completions` kept solely for synthetic mock tests (`SYMON_CPP_CHAT_API=completions`). Remove once all mock tests target `/v1/chat/completions`. | Open (tracked) |
| `TS-02` | `engine/api/{config_322m,transformer_322m}.py` (removed) | Model Runtime | Reconciled onto canonical [`training/engines/transformer_torch/`](../training/engines/transformer_torch/) and deleted duplicates in R2 (`090dca5`). | Closed (`090dca5`) |
| `TS-03` | [`portal/stdio_bridge.py`](../portal/stdio_bridge.py) (`# TEMP-SCAFFOLD` L3, `59`L) | Shared IPC | Thin re-export compatibility wrapper delegating to [`shared/ipc/`](../shared/ipc/). Remove once any remaining external/ad-hoc script callers import `shared.ipc` directly. | Open (tracked) |

*(New refactors introducing temporary code must tag `# TEMP-SCAFFOLD(owner=<role>, exit=<condition>)` in source and register here before PR/merge.)*

---

## 8. Authoritative Architectural Ownership Matrix

| Architectural Responsibility | Authoritative Permanent Home | Must Own | Must NOT Own |
| :--- | :--- | :--- | :--- |
| **Root Ops & Service Init** | [`Makefile`](../Makefile), [`systemd/`](../systemd/), [`scripts/start_stack.sh`](../scripts/start_stack.sh) | Process launch, env loading (`~/.config/symon`), port binding, disk/trainer preflight | Domain business logic or API request serialization |
| **Shared Machine-Local IPC** | `shared/ipc/` (below `engine`, `portal`, `bridges`) | `StdioAsgiProxyClient`, `StdioMcpProxyClient`, `UdsAsgiProxyClient`, `_UnixHttpConnection`, `local_transport.json` state, `http` worker supervision | FastAPI route definitions, Flask views, auth policy, or Stripe/inference secrets |
| **Engine Composition Root & API** | [`engine/api/app.py`](../engine/api/app.py) + `engine/api/routes/*.py` + `dependencies.py` + `schemas.py` | Lifespan wiring, CORS/CSRF middleware, `Depends` guards, typed request/response contracts, router mounting | Inline domain workflows, raw SQLite migrations, or imports from `portal/` or `bridges/` |
| **Shared Services & Persistence** | `engine/api/hooks/` (`services/` + repositories) | Identity/sessions (`auth`), atomic wallet & Stripe webhooks (`billing`), Open MCP gateway/orchestrator, feedback inbox, IDE/Dot/GPU orchestration, WAL backups | HTTP framework coupling (`FastAPI`/`Request` objects) or HTML/UI rendering |
| **First-Party Domain Apps & Compute** | [`engine/app/`](../engine/app/) + [`first_party_registry.py`](../engine/app/first_party_registry.py) | Symbolic calc/plot (`ravencalc`), image cutout/SVG (`sigils`), media streaming (`streamer`, `live`), `mining`, `remix`, `voice`, tool adapters | Sibling app cross-imports or duplicated user auth/wallet DB code |
| **AI/ML Architectures & Training** | [`training/engines/`](../training/engines/) & [`training/`](../training/) tracks | Single canonical PyTorch architecture definitions (`transformer_torch/{config_322m,transformer_322m}.py`), training loops, evals, GGUF export | Duplicate copies in `engine/api/`; ad-hoc HTTP proxy helpers |
| **External MCPs & Client SDKs** | [`bridges/`](../bridges/) (`mcp-inputs/`, `mcp-outputs/`, `sdks/`) | External/local MCP servers, JSON-RPC adapters, typed client SDKs (`rs`, `python`, `ts`, `swift`) | Re-reaching into `engine/` SQLite files or `portal/` UI modules |
| **Portal Proxy & Frontend** | [`portal/flask_app.py`](../portal/flask_app.py), [`portal/web/src/`](../portal/web/src/), [`portal/app/`](../portal/app/) | Security headers, SPA delivery, shared-IPC proxying, UI state hooks, components, CSS partials, native Swift/Kotlin shells | Backend business/pricing calculation, dead duplicate parsers, or `engine/` Python imports |
| **Verification & Governance** | [`tests/`](../tests/), [`platform/`](../platform/), [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](ARCHITECTURAL-COVERAGE-REGISTER.md) | Shared browser/API test harnesses, capability/agent/skill generators, architectural invariants | Live customer data mutation or weakened test assertions |

---

## 9. Contract-Preserving Root-Outward Migration Order (R1–R10 Executed Locally on `arch/progressive-reconciliation`)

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
11. **R10 — Chat/Media Router Decomposition (`HEAD`):** Decomposed `engine/api/routes/chat_and_media.py` (`1,022`L -> `210`L) into `chat_helpers.py` (`191`L), `chat_media_bridge.py` (`265`L), and `chat_backends.py` (`421`L), and restored `ChatMessage`, `_content_to_text`, and `_format_messages` facade exports on `engine/api/app.py` (`331`L).
