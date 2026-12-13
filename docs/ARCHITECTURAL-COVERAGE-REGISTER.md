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
| [`engine/api/app.py`](../engine/api/app.py) (`4,365` lines) | L1 Root & L3 API | Backend API | `requires_refinement` | Composes app startup, Pydantic models, auth guards, chat/inference, billing, admin, feedback, dot, and IDE endpoints in one file. Decompose into cohesive domain `APIRouter` modules under a dedicated subpackage (`engine/api/routes/` or similar) while keeping exact URLs, Schemas, and re-exports intact. |
| [`engine/api/webhook_edge.py`](../engine/api/webhook_edge.py) | L3 API & L5 Service | Backend API | `requires_refinement` | Directly imports `portal.stdio_bridge`, violating the `engine/`-never-imports-`portal/` boundary. Extract transport IPC client into a zone-neutral module below `engine/` and `portal/`. |
| [`engine/api/config_322m.py`](../engine/api/config_322m.py) & [`engine/api/transformer_322m.py`](../engine/api/transformer_322m.py) | L4 Engine & L6 Data | Model Runtime / Training | `requires_refinement` | Diverged duplicate copies (`SHA-256` differs from `training/engines/transformer_torch/{config_322m,transformer_322m}.py`). Reconcile single canonical model/config definition and consume cleanly without drift. |
| [`engine/api/stdio_server.py`](../engine/api/stdio_server.py), `inputs/`, `outputs/`, `set_password.py`, `run_api.sh`, `stripe_setup.sh`, `requirements.txt`, `PORT` | L1 Init, L3 IPC & L5 Service | Backend API | `compliant` | Compact transport/CLI wrappers and declarative provider registries (`inputs/`, `outputs/`). |
| [`engine/api/hooks/training_hook.py`](../engine/api/hooks/training_hook.py) (`2,368` lines) | L4 Engine & L5 Service | AI Training Control | `requires_refinement` | Combines job scheduling, subprocess process supervision, dataset inspection, and telemetry formatting in one large module. Split into config/state store, runner, and telemetry presenter. |
| [`engine/api/hooks/billing_hook.py`](../engine/api/hooks/billing_hook.py) (`1,595` lines) | L3 Contract & L5 Billing | Commercial Billing | `requires_refinement` | Mixes Stripe REST client, webhook HMAC verification, product catalog, and atomic SQLite reservation/clawback ledger. Separate SQLite ledger repository from Stripe gateway adapter while keeping `BillingLedgerHook` public API stable. |
| [`engine/api/hooks/open_mcp_gateway.py`](../engine/api/hooks/open_mcp_gateway.py) (`1,481` lines) & [`open_mcp_orchestrator.py`](../engine/api/hooks/open_mcp_orchestrator.py) (`932` lines) | L3 Contracts, L4 Orchestration & L5 MCP | Backend / MCP | `requires_refinement` | Heavy modules mixing registry metadata, SSRF network guards, SQLite caching, tool-call regex parsing, and two-phase LLM loop. Separate SSRF/cache/registry store cleanly from orchestration state machine. |
| [`engine/api/hooks/auth_hook.py`](../engine/api/hooks/auth_hook.py) (`1,266` lines) | L3 Auth & L5 Identity | Auth / Security | `requires_refinement` | Combines password hashing, session/cookie/token auth, email verification, invite codes, settings switch, and SQLite schema migrations. Split repository/migrations from session/token policy. |
| [`engine/api/hooks/connector_hook.py`](../engine/api/hooks/connector_hook.py) (`880`), `ide_hook.py` (`692`), `dot_hook.py` (`554`), `feedback_hook.py` (`531`) | L5 Service & L6 Persistence | Backend API | `requires_refinement` | Functional domain boundaries, but each couples domain workflows directly with raw SQLite SQL and state machines; extract repository helpers over time. |
| [`engine/api/hooks/cpp_openweight.py`](../engine/api/hooks/cpp_openweight.py) (`413`), `cpp_hook.py` (`364`), `cpp_stdio_client.py` (`293`), `chat_guard.py` (`296`), `queue_guard.py` (`300`), `gpu_changer.py` (`160`), `backup_hook.py` (`370`), `telemetry_hook.py` (`289`), `model_hook.py` (`315`), `teach_hook.py` (`150`), `minio_hook.py` (`102`), `mcp_stdio_client.py` (`127`), `transport_switch.py` (`76`), `context_json.py` (`61`) | L4 Inference & L6 Adapter | Inference / Runtime / Infra | `compliant` | Cohesive single-purpose modules wrapping native `symon-stdio`, stop-tag guards, VRAM leasing, SQLite hot backup, MinIO sync, and transport switching. *(Note: unify legacy `cpp_hook.py` into `cpp_openweight.py` once legacy completion mocks migrate.)* |
| `engine/api/data/` (live SQLite WALs, `symon-api.sock`, backups, runtime JSONs, IDE attachments, training logs) | Zone 0 Runtime Data | Production Ops | `exempt_with_justification` | Live customer/production data (`Zone 0`). Gitignored; touched solely via verified APIs and online `backup_hook.py` snapshots. |

### 2.2 `engine/app/` (First-Party Capabilities & Domain Apps)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`engine/app/__init__.py`](../engine/app/__init__.py) & [`engine/app/first_party_registry.py`](../engine/app/first_party_registry.py) | L5 App Registry | Chief Architect / Apps | `compliant` | Clean declarative FastAPI router mount (`register_app_routers`) and unified first-party tool/card registry (`FirstPartyAppSpec`). |
| [`engine/app/ravencalc/`](../engine/app/ravencalc/) (`ravencalc.py`, `symbolic.py`, `steps.py`, `plotter.py`, `routes.py`, `test_*.py`) | L4 Symbolic Engine & L5 App | App Engineering | `compliant` | Textbook modular domain separation: SymPy isolated inside `symbolic.py`, declarative `OPERATIONS` table, dedicated `plotter.py` & `steps.py`, thin Flask/FastAPI-agnostic routes with dependency injection for auth/billing guards. |
| [`engine/app/sigils/`](../engine/app/sigils/) (`routes.py` `747`L, `matte.py`, `render.py`, `png.py`, `listen.py`, `upload.py`, `cutout_worker.py`, `segment.py`, `test_sigils.py`) | L4 Vision/SVG & L5 App | Imager / Sigils | `requires_refinement` | Rendering, matte extraction, PNG encoding, and cutout workers are cleanly separated; `routes.py` (`747` lines) mixes upload validation, worker dispatch, and SSE/HTTP handlers and should extract service orchestration. |
| [`engine/app/streamer/`](../engine/app/streamer/) (`sessions.py` `1,336`L, `guide/` `926`L, `safefetch.py` `707`L, `routes.py` `517`L, `epg.py`, `m3u.py`, `xtream.py`, `test_*.py`) | L4 Media & L5 App | SymonTV / Streamer | `requires_refinement` | M3U/Xtream/EPG/SSRF parsers are separated cleanly, while `sessions.py` (`1,336` lines) bundles session lifecycle, subprocess ffmpeg supervision, and playlist state. Split session store vs ffmpeg runner. |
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
| [`portal/stdio_bridge.py`](../portal/stdio_bridge.py) (`739` lines) | L3 Transport Bridge | Portal / Shared IPC | `requires_refinement` | Holds shared UDS/stdio connection pooling used by both `portal/flask_app.py`, `engine/api/webhook_edge.py`, and `bridges/`. Move shared IPC transport primitives into a shared low-level transport package outside `portal/` so `engine/` and `bridges/` never depend inward on `portal/`. |
| [`portal/design/symon-design-tokens.json`](../portal/design/symon-design-tokens.json) | L2 Config & L7 Tokens | Frontend / Apple UI | `compliant` | Single cross-platform token specification shared cleanly across React CSS variables and `SymonDesignTokens.swift`. |
| `portal/web/src/{apps,data,nav,utils,assets}/`, `main.jsx`, `App.jsx`, `LandingPage.jsx`, `GalleryPage.jsx`, `LearnPage.jsx`, `RavenCalcPage.jsx`, `NotFoundPage.jsx`, `PortalPage.jsx` (`882`L) | L7 Frontend Web | Frontend / UX | `compliant` | Declarative routing (`destinations.js`), reusable app card registry (`apps/registry.js`), thin route pages (monitor `PortalPage.jsx` growth). |
| [`portal/web/src/pages/SymonChatPage.jsx`](../portal/web/src/pages/SymonChatPage.jsx) (`2,704` lines) & [`AdministrationPage.jsx`](../portal/web/src/pages/AdministrationPage.jsx) (`2,230` lines) | L7 Frontend Page & State | Frontend / UX | `requires_refinement` | Mega-pages coupling SSE streaming state, conversation persistence, modal visibility, billing actions, admin tables, and JSX markup. Decompose into focused controller hooks (`useChatSession`, `useAdminConsole`) and section components while preserving DOM IDs and behavior. |
| [`portal/web/src/components/`](../portal/web/src/components/) (`RichMessageRenderer.jsx` `949`L, `TrainingStudio.jsx` `764`L, `PluginPickerDialog.jsx` `625`L, `RavenCalcWidget.jsx` `583`L vs compact `FirstPartyAppCard.jsx`, `TopBar.jsx`, `Icons.jsx`, `ChatComposer.jsx`, etc.) | L7 Frontend UI | Frontend / UX | `requires_refinement` | Most primitives and cards are clean; `RichMessageRenderer.jsx`, `TrainingStudio.jsx`, and `PluginPickerDialog.jsx` mix complex parsers, tool cards, and heavy dialogs and benefit from subcomponent decomposition. |
| [`portal/web/src/styles/apple-dark.css`](../portal/web/src/styles/apple-dark.css) (`5,422` lines) & `theme.css` | L7 Styling | Frontend / UX | `requires_refinement` | Single monolithic stylesheet spanning global tokens, layout shells, markdown/KaTeX prose, billing dialogs, admin panels, and `.rc-*` widgets. Split into imported CSS partials by layer (`tokens`, `layout`, `chat`, `components`, `apps`) loaded cleanly via Vite. |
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
| [`bridges/mcp-outputs/symon-mcp/`](../bridges/mcp-outputs/symon-mcp/) | L3 MCP Output & L5 Service | MCP Engineering | `requires_refinement` | Local `hooks/{api_hook,cpp_hook}.py` bridge into `engine.api.hooks` and `portal.stdio_bridge` directly. Standardize on neutral transport client interfaces so `bridges/` communicates strictly via IPC/HTTP contracts. |
| [`bridges/sdks/{python,rs,ts,swift}/`](../bridges/sdks/) | L5 Multi-Lang SDKs | SDK Engineering | `compliant` | Consolidated production SDK targets with dedicated test suites (`rs/target/` build dir is `exempt_with_justification`). |
| `bridges/sdks/experimental/{cpp,go,wasm}/` | Experimental R&D | SDK R&D | `exempt_with_justification` | Explicitly frozen experimental targets kept out of production maintenance per [`bridges/sdks/README.md`](../bridges/sdks/README.md). |

---

## 5. Training Zone (`training/`)

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| `training/engines/{bitnet_158,hybrid_mamba,latent_diffusion,multimodal_omni,vision_cnn}/` | L4 Model Engines | Model Architecture | `compliant` | Six architecture families isolated under `engines/` with declarative `engine.json` contracts and READMEs. |
| [`training/engines/transformer_torch/`](../training/engines/transformer_torch/) (`train_bin.py` `766`L) | L4 Model Engine | AI Training | `requires_refinement` | Clean engine isolation overall, but `config_322m.py` & `transformer_322m.py` diverged from duplicates in `engine/api/`, and `train_bin.py` combines CLI, loop, optimizer, and checkpoint logic. Reconcile single canonical model definition. |
| [`training/symon-27b/`](../training/symon-27b/) & [`training/symon-14b-coder/`](../training/symon-14b-coder/) (`run_coder_rung.py` `1,773`L) & `symon-322m-instruct/` (`train_sft.py` `747`L) | L4 Training & Benchmarks | AI Training | `requires_refinement` | `run_coder_rung.py` (`1,773`L) merges ladder scheduling, offloaded optimizer setup, evaluation, and logging; `symon-27b/` mixes fine-tuning with 5 benchmark scripts and ad-hoc result JSONs that belong under shared `evals/` harness utilities. |
| All 17 recipe tracks (`symon-0.5b-nano`, `symon-2b-bit`, `symon-7b-omni`, `symon-8b-flow`, `symon-12b-vision`, `symon-14b-core`, `symon-14b-think`, `symon-21b-a3.6b-pro`, `symon-{compare,describe,generate,inspect,read,repair,restore,restyle,sticker,upscale}`), `evals/`, `registry.json`, `sync_artifacts.sh`, `test_all.py`, `Makefile`, `docs/` | L2 Recipes, L4 Evals & L8 Tests | AI Training | `compliant` | Declarative `recipe.json` configs referencing shared `engines/` plus unified `test_all.py` and SHA-256 verified `sync_artifacts.sh`. *(Monitor `training/docs/build_visual_guide_pdf.py` `1,188`L doc generator as pure doc tooling.)* |
| `training/**/{checkpoints,exports,runs,data}/` | Binary Artifacts / Shards | Storage / MinIO | `exempt_with_justification` | Multi-GB checkpoints, GGUFs, and tokenized parquet shards mirrored via MinIO/SymonCloud (`gitignored`). |

---

## 6. Platform, Scripts, Tests, Docs & Customizations

| Path / Component | Layer | Primary Owner | Status | Architectural Assessment & Action |
| :--- | :--- | :--- | :--- | :--- |
| [`platform/skills/`](../platform/skills/), [`platform/agents/`](../platform/agents/), [`platform/factory/`](../platform/factory/), `platform/{linux,mcp,mobile}/` | L2 Governance & L5 Scaffolding | Platform / Architecture | `compliant` | Reconciled generators (`sync_skills.py`, `sync_agents.py`), separated internal vs public MCP configs, schema-validated manifests (`engineering_preflight.py`). |
| [`platform/registry/build_platform_catalog.py`](../platform/registry/build_platform_catalog.py) (`1,035` lines) | L2 Registry Generator | Platform Engineering | `requires_refinement` | Embeds 100+ static catalog records alongside audit/generation logic in one script; separate raw capability data cleanly from generation/validation code over time. |
| [`scripts/`](../scripts/) (operational scripts `start_stack.sh`, `deploy-react-flask.sh`, `rollback-react-flask.sh`, `test-preflight.sh`, `symoncloud_storage.sh`, `install_ios_portfolio.sh`, `harden_host.sh`, `engineering_preflight.py`, `lib/`, `symon-*/`) | L1 Launchers & L8 Deploy | DevOps / Platform | `compliant` | Cohesive single-purpose shell/Python utilities with atomic backup/rollback and disk guards; 20 thin model launch directories delegating to shared helpers. |
| [`scripts/symon_watchdog.py`](../scripts/symon_watchdog.py) (`931`L), [`symon_app_factory.py`](../scripts/symon_app_factory.py) (`883`L), [`symon_mining_rd.py`](../scripts/symon_mining_rd.py) (`616`L), [`scripts/gdrive_dedup/nested_archives.py`](../scripts/gdrive_dedup/nested_archives.py) (`1,133`L) | L5 Daemons & L8 Tooling | Automation / Infra | `requires_refinement` | Autonomous scheduler/daemon scripts bundle lock management, queueing, reporting, and domain logic in large scripts; split domain workers from loop runner when modifying. |
| [`tests/`](../tests/) (`40+` test modules + `verify_stack.py`, `run_graphite_checks.sh`, `_stub_api_runner.py`) | L8 Verification | QA / Testing | `requires_refinement` | Strong real-fixture end-to-end coverage; oversized multi-page specs (`test_site_navigation_and_minio.py` `1,261`L, `test_graphite_browser_checks.py` `901`L) share test harness responsibilities (`_GBC`) and should split shared Chromium harness fixtures into a dedicated helper (`tests/_browser_harness.py` or similar). |
| [`docs/`](../docs/) (`ARCHITECTURE.md`, `ARCHITECTURAL-COVERAGE-REGISTER.md`, `CAPABILITY-REGISTRY.json`, `EXECUTIVE-DASHBOARD.md`, `SKILL-REGISTRY.md`, `AGENT-REGISTRY.md`, `mining/`, `SYMONFLEX/`, historical reports) | L2 Documentation | Technical Docs | `requires_refinement` | Canonical specs/registries are clear, while several overlapping point-in-time reports and worklogs accumulate in root `docs/`; consolidate historical snapshots under dated receipts/archives when editing docs. |
| [`.agents/rules/{architecture,git-checkpoints}.md`](../.agents/rules/architecture.md), [`.agents/skills/{symoneural-architecture,symoneural-progressive-development}/`](../.agents/skills/symoneural-architecture/SKILL.md), `symoncloud-storage/`, `.agents/agents/`, `.agents/skills.json` | L2 Agent Governance | Architecture / Platform | `compliant` | Always-on workspace rules (`trigger: always_on`), progressive architecture & checkpoint skills, reconciled symlinks. |
| `.agents/skills/{stripe-*,connect-*,metronome}/` | Vendor Skills | Third-Party Stripe | `exempt_with_justification` | External vendor-distributed skill packs preserved unmodified. |
| `.venv/`, `.deploy-backup/`, `.worktrees/{app-factory,dev-apps,mining-systems}/`, `.git/` | Env / Backups / Sandboxes | Runtime / VCS | `exempt_with_justification` | Virtual environment, rollback snapshots, and isolated parallel worktrees managed outside primary source layout. |

---

## 7. Temporary Scaffolding Tracker

Any temporary compatibility shim, dual-route alias, fallback adapter, or transitional copy added during refactoring MUST appear below until removed:

| ID | Location | Tag Owner | Purpose & Exit Criteria | Status |
| :--- | :--- | :--- | :--- | :--- |
| `TS-01` | [`engine/api/hooks/cpp_hook.py`](../engine/api/hooks/cpp_hook.py) (`legacy_cpp_chat_completion`) | Inference / API | Legacy completion path kept alongside `cpp_openweight.py` solely for synthetic test mocks and `SYMON_CPP_CHAT_API=completions`. Remove/converge once all mock tests use `chat_completions`. | Open (tracked) |
| `TS-02` | [`engine/api/config_322m.py`](../engine/api/config_322m.py) & `transformer_322m.py` | Model Runtime | Pre-existing duplicate model/config files alongside `training/engines/transformer_torch/`. Reconcile single canonical import path without breaking standalone API deploy. | Open (tracked) |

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

## 9. Contract-Preserving Root-Outward Migration Order

Execute refinements incrementally from root/shared foundation outward, creating one local commit per cohesive increment:

1. **R1 — Shared IPC Extraction (`shared/ipc/` & deploy mirror awareness):** Extract UDS/stdio/HTTP IPC & `transport_switch` primitives into `shared/ipc/` with thin backward-compatible shims at `portal/stdio_bridge.py` & `engine/api/hooks/transport_switch.py`; eliminate illegal `engine/api/webhook_edge.py -> portal.stdio_bridge` and `bridges -> portal.stdio_bridge` imports; extend `scripts/deploy-react-flask.sh` copy rules safely.
2. **R2 — Single Source of 322M Model Truth:** Reconcile `ModelConfig.from_dict` safely into canonical [`training/engines/transformer_torch/config_322m.py`](../training/engines/transformer_torch/config_322m.py), re-point [`engine/api/hooks/model_hook.py`](../engine/api/hooks/model_hook.py) to canonical `training.engines.transformer_torch`, and retire duplicate `engine/api/{config_322m,transformer_322m}.py` (closing `TS-02`).
3. **R3 — API Dependencies, Schemas & Router Decomposition (`engine/api/`):** Carve cohesive `APIRouter` & dependency/schema modules under `engine/api/` (preserving `app.py` module-level attributes/hooks that callers and tests patch, plus exact routes/status codes).
4. **R4 — Hooks/Services Separation (`engine/api/hooks/` & `cpp_hook`):** Extract cohesive helper/repository slices from monolithic hooks (`billing_hook.py`, `auth_hook.py`, `training_hook.py`, `open_mcp_gateway.py`, `open_mcp_orchestrator.py`) while keeping public class signatures intact.
5. **R5 — First-Party App & Bridge Refinement (`engine/app/`, `bridges/`):** Decouple `engine/app/sigils/routes.py` service helpers, split `engine/app/streamer/sessions.py` store vs process runner, and decouple `bridges/mcp-outputs/symon-mcp/hooks/` cleanly onto `shared.ipc`.
6. **R6 — Training Track & Eval Consolidation (`training/`):** Extract shared benchmark/HTTP/UDS helpers for `training/symon-27b/` (`stress_test_commercial.py`, `benchmark_*.py`) onto `shared.ipc` and modularize `training/symon-14b-coder/run_coder_rung.py`.
7. **R7 — Frontend Pages, Components & CSS Partials (`portal/web/src/`):** Remove unused duplicate Markdown/CodeBlock functions in `SymonChatPage.jsx`, split conversation storage/helpers & `AdministrationPage.jsx` section tabs, factor `RichMessageRenderer.jsx`, and split `apple-dark.css` cleanly into Vite-bundled CSS partials verified via `vite build`.
8. **R8 — Platform, Scripts & Test Harness Hygiene (`platform/`, `scripts/`, `tests/`):** Externalize static JSON capability catalog data out of `platform/registry/build_platform_catalog.py`, consolidate shared test fixture utilities where high-leverage (`tests/_browser_harness.py`), and update this register cleanly in Step 9.
