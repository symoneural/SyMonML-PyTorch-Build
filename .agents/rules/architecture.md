---
trigger: always_on
description: SyMoNeuRaL permanent architectural methodology — recursive top-down decomposition, ownership, dependency direction, pre-code placement, scaffolding reconciliation, and contract preservation across all layers of SymonStack.
---

# SyMoNeuRaL Permanent Architectural Standard

Apply this methodology unconditionally on every task, across every model, and recursively at every level of `/home/google/SymonStack` — **not** only APIs. For detailed procedures, checklists, and refactoring workflows, activate [`.agents/skills/symoneural-architecture/SKILL.md`](../skills/symoneural-architecture/SKILL.md) alongside [`.agents/skills/symoneural-progressive-development/SKILL.md`](../skills/symoneural-progressive-development/SKILL.md), follow [`.agents/rules/git-checkpoints.md`](./git-checkpoints.md), and consult [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../../docs/ARCHITECTURAL-COVERAGE-REGISTER.md).

## 1. Recursive Scope (All 8 Repository Layers)

Every architectural principle below applies recursively from top-level topology down to individual helpers:
1. **Root Entry Points & Initialization:** `Makefile`, launcher scripts, `systemd/`, canonical `engine.api.app` ([`engine/api/app.py`](../../engine/api/app.py)), `portal/flask_app.py`, `portal/web/src/main.jsx`, native app entry points (`@main`, `MainActivity`). Keep composition/bootstrap thin and declarative without module-aliasing hacks.
2. **Configuration & Dependency Management:** Pin dependencies once per runtime (`requirements.txt`, `portal/web/package.json` + `pnpm-lock.yaml`, `Cargo.toml`, `Package.swift`, `pyproject.toml`, Gradle, `training/*/recipe.json`); isolate environment secrets strictly outside Git (`~/.config/`).
3. **APIs, Interfaces & Contracts:** `/v1/*`, `/api/*`, UDS (`0600`), `stdio` NDJSON, Open MCP JSON-RPC, and SDK types must have explicit versioned request/response contracts with auth, validation, idempotency, and metering separated from business compute.
4. **Engines, Runtimes & Model Execution:** Keep CUDA/C++ inference (`engine/cpp/symon_stdio.cpp`, `cpp_stdio_client.py`, `cpp_openweight.py`), GPU leasing (`gpu_changer.py`), PyTorch/vision/diffusion trainers (`engine/training/*`), live-learning adapters (`engine/learning/*`), and domain engines (`engine/app/*`) cleanly isolated behind narrow engine boundaries.
5. **Applications, Services & Shared Libraries:** Reuse first-party registries, SDKs, and shared kits (`engine/app/first_party_registry.py`, `portal/web/src/apps/`, `SymonKit`, `bridges/sdks/{rs,python,ts,swift}`) instead of cloning subsystems.
6. **Classes, Functions, Imports & Data Structures:** Single cohesive responsibility per module/class/function, shallow nesting with early returns, acyclic module imports, canonical schemas (`sympy`/`torch`/ORM internals wrapped in dedicated adapter modules).
7. **Frontend Components & Native Applications:** Separate presentation components, domain widgets, state/network hooks, routing, and design tokens (`portal/design/symon-design-tokens.json`, `SymonDesignTokens.swift`, `apple-dark.css`).
8. **Testing, Packaging & Deployment:** Test behavior via isolated temporary fixtures (`tests/`, `training/test_all.py`, native SDK tests); deploy via verified atomic scripts (`scripts/deploy-react-flask.sh`, `scripts/install_ios_portfolio.sh`, `scripts/symoncloud_storage.sh`).

## 2. Core Architectural Invariants

1. **Top-Down Functional Decomposition:** Decompose from system boundary -> subsystem/domain -> cohesive module -> small helper before writing code. Never extend monoliths by appending unrelated routes, UI screens, or utilities onto catch-all files.
2. **Explicit Architectural Ownership & Single Source of Truth:** Every capability, config struct, model definition, schema, and doc has one canonical owner. Never copy-paste modules across zones (`engine/`, `portal/`, `bridges/`, `training/`, `platform/`).
3. **Predictable Dependency Direction (Acyclic Layers):**
   - `Entrypoints / Transport` -> `Orchestration / Use-Cases` -> `Domain / Engines` -> `Persistence / External Adapters` -> `Upstream / Vendor`.
   - `engine/` **never** imports `portal/` or `bridges/`.
   - `portal/` **never** imports `engine/` Python internals; local IPC goes strictly over `stdio` / `AF_UNIX` (`0600`) or HTTP/SSE.
   - Domain engines wrap third-party libraries (`sympy`, `llama.cpp`, `stripe`, `torch`) behind narrow internal interfaces.
4. **Human-Readable Execution Paths & Separation of Concerns:** Keep routing/auth/billing/metering/validation at the boundary, pure computation or domain orchestration inside the core, persistence in dedicated repositories/hooks, and rendering in UI views.
5. **Pre-Code Placement Invariant:** **Before creating or moving any code**, check `docs/ARCHITECTURAL-COVERAGE-REGISTER.md`, `PROJECT-MAP.md`, and existing modules to determine its permanent home and owner. Do not drop permanent features into `scripts/`, `hooks/`, or catch-all files for convenience.
6. **Temporary Scaffolding Discipline:** Any transitional shim, migration alias, feature bridge, or temporary copy MUST be explicitly tagged in code/comments as `TEMP-SCAFFOLD(owner=<role>, exit=<condition>)`, recorded cleanly, and reconciled/removed before final production acceptance.
7. **Contract & Upstream Preservation:** Preserve all working functionality and external HTTP/SSE/IPC/CLI contracts. Never arbitrarily restructure upstream or third-party source trees (`engine/cpp/src/llama.cpp`, `node_modules`, `.venv`, vendored dependencies) — wrap them at the boundary.
8. **Architectural Acceptance Gate:** Passing functional unit/browser tests alone does **not** establish acceptance. A change is accepted only when both functional behavior AND architectural placement, ownership, dependency direction, scaffolding cleanup, and register status pass review.
9. **Reconcile — Never Clobber:** Do not overwrite existing skills, rules, or working contracts; reconcile additions additively and maintain existing registries (`platform/skills/`, `platform/agents/`, `.agents/`, `docs/`).
10. **Functional Ownership Over Feature or Initiative Grouping:** Functional ownership always takes precedence over feature, initiative, or prompt grouping across every domain (`training`, `inference`, `image generation`, `coding`, `RavenCalc`, `storage`, `MCP`, `hardware integration`, `learning`, etc.).
    - Extend SymonStack's established authoritative functional root layers (for example `engine/training/`, `engine/learning/`, `engine/app/<domain>/`, `engine/api/routes/`, `shared/`, `portal/`, `bridges/`, `training/`, `platform/`, `scripts/`, `tests/`, `docs/<domain>/`) rather than creating a parallel feature hierarchy with duplicated sub-layers (such as `<feature>/{engine,api,services,tests,docs}/`), and preserve cohesive polyglot zone ownership (`engine/`, `portal/`, `bridges/`, `training/`) rather than flattening into single-app root `main.py`/`api/`/`services/`/`applications/`/`config/` directories (`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`).
    - Apply this rule recursively: keep tests in `tests/` (or canonical package test suites where packaging requires), operational scripts in `scripts/`, CSS/UI primitives grouped by UI layer rather than historical rollout waves, and cross-zone utilities in `shared/`.
    - **Independent Boundaries:** Preserve genuinely independent applications, packages, firmware targets, and upstream trees (`engine/cpp/src/llama.cpp/`, `portal/app/apple/*`, `portal/app/android/SymonTV/`, `bridges/sdks/*`, `bridges/mcp-inputs/symon-{trade,weather}/`, `firmware/symon-mining-os/`, and standalone-packaged `engine/app/remix/`), keeping their build/packaging/license boundaries intact rather than forcing artificial assimilation.

## 3. Root-Level Directory Responsibilities

| Root Directory | Authoritative Functional Responsibility | Boundary Classification |
| :--- | :--- | :--- |
| `.agents/` | Always-on workspace rules, methodology skills, references, and git checkpoint policy. | Repository governance |
| `shared/` | Zone-neutral constants, data models, policies, and pure helpers safe for import across zones. | Shared core contracts |
| `engine/` | Backend execution runtime: `engine/api/` (FastAPI/SSE/UDS/billing/auth + canonical `engine.api.app` & `engine/api/routes/*`), `engine/app/` (framework-free domain capabilities + standalone-packaged `remix/`), `engine/training/` (PyTorch/vision/diffusion architectures & trainers), `engine/learning/` (live teaching, capacity monitor, modalities), `engine/cpp/` (CUDA/stdio inference + wrapped `src/llama.cpp`), `engine/storage/` (MinIO/storage service). | Integrated runtime (+ exempt upstream `src/llama.cpp`) |
| `portal/` | Customer/admin web gateway (`flask_app.py`), `portal/web/` (React/Vite UI), `portal/design/` (design tokens), and independent native apps (`portal/app/apple/*`, `portal/app/android/SymonTV/`). | Web gateway + independent native apps |
| `bridges/` | External protocol bridges: `bridges/mcp-outputs/` (MCP gateway/servers), independent `bridges/mcp-inputs/`, and standalone client SDK packages (`bridges/sdks/`). | Protocol adapters & independent packages |
| `training/` | Model datasets, declarative adaptation recipes (`recipe.json`), checkpoints/cores (`training/cores/`), run launchers, and model evaluation (`evals/`, `test_all.py`); model architecture/training code lives in `engine/training/` and interactive learning in `engine/learning/`. | ML training tracks & artifacts |
| `platform/` | App Factory templates/registries (`platform/factory/`), domain skills (`platform/skills/`), agent definitions (`platform/agents/`), and platform capability tooling. | Engineering platform catalog |
| `scripts/` | Operational CLI entrypoints for builds, deployment, backups, storage sync, preflight, and host hardening; delegates domain logic cleanly to library modules. | Operational CLI layer |
| `tests/` | Centralized verification suites (unit, integration, API, UI/browser, governance, and benchmark verification) organized by subsystem/domain. | Verification suite |
| `docs/` | Canonical architectural coverage ledger, executive dashboards, security audits, storage specs, and domain documentation (`docs/<domain>/`). | Documentation layer |
| `systemd/` | Systemd unit definitions, service wrappers, and drop-in hardening templates. | Host service configuration |
| `firmware/` | Cross-compiled embedded targets & dual-license BSP isolation (`firmware/symon-mining-os/`: C `symon-minerd-ctl`, Yocto `.bb`, DTS, U-Boot FIT, QEMU VM harness). | Independent embedded target |
| `.worktrees/` | Ephemeral git worktree checkouts for isolated concurrent development (gitignored; never treated as source ownership). | Ephemeral dev isolation |
