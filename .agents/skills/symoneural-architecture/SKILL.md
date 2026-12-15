---
name: symoneural-architecture
description: >-
  Permanent SyMoNeuRaL architectural development methodology. Use before designing, placing, writing, refactoring, reviewing, or accepting code anywhere in SymonStack — spanning root entry points, configs, APIs, inference engines, apps, classes/functions/data structures, frontend/native UIs, tests, packaging, and deployment. Enforces top-down decomposition, ownership, dependency direction, scaffolding cleanup, and architectural acceptance beyond passing tests.
license: SymonSaysLLC Proprietary License 1.0
---

# SyMoNeuRaL Architecture & Structural Discipline

Operationalizes the always-active workspace rule [`.agents/rules/architecture.md`](../../rules/architecture.md) and maintains [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../../../docs/ARCHITECTURAL-COVERAGE-REGISTER.md).

This skill is **repository-wide and recursive**. Backend API separation (`engine/api/app.py`) is only one concrete illustration; the exact same structural invariants apply at every directory, package, class, function, import, data structure, UI tree, script, and build pipeline.

---

## 1. Recursive Scope Across All 8 Layers

Apply top-down decomposition, single ownership, and clean interfaces inside **every** layer:

| Layer | Representative Paths | Structural Standard |
| :--- | :--- | :--- |
| **1. Root Entry Points & Init** | `Makefile`, `systemd/*.service`, `scripts/start_stack.sh`, `engine/api/app.py`, `portal/flask_app.py`, `portal/web/src/main.jsx`, native `@main` / `MainActivity` | Composition roots wire dependencies, config, middleware, and routers declaratively; zero buried business logic or ad-hoc side effects at import time. |
| **2. Config & Dependencies** | `requirements.txt`, `portal/web/package.json`, `Cargo.toml`, `Package.swift`, `training/*/recipe.json`, `docs/CAPABILITY-REGISTRY.json`, `.agents/` | One canonical dependency manifest per runtime; declarative schemas over scattered magic constants; secrets live solely outside Git (`~/.config/`). |
| **3. APIs, Interfaces & Contracts** | `/v1/*`, `/api/*`, `stdio` NDJSON, `0600` UDS, Open MCP JSON-RPC, Webhooks | Explicit versioned request/response models; auth, rate-limit, idempotency, and metering separated cleanly from domain handlers; preserve wire compatibility during refactors. |
| **4. Engines, Runtimes & Inference** | `engine/cpp/symon_stdio.cpp`, `engine/api/hooks/cpp_openweight.py`, `engine/api/hooks/cpp_stdio_client.py`, `engine/api/hooks/gpu_changer.py`, `engine/training/*` | Native CUDA/PyTorch/diffusion/TTS/symbolic runtimes sit behind narrow internal interfaces; never mix inference IPC or VRAM leasing into route handlers. |
| **5. Apps, Services & Shared Libs** | `engine/app/{ravencalc,sigils,streamer,live,mining,remix,voice}/`, `engine/app/first_party_registry.py`, `bridges/{mcp-inputs,mcp-outputs,sdks}/`, `SymonKit` | First-party subsystems own their domain logic and publish router/tool contracts; cross-app reuse flows through shared registries/SDKs, never sibling cross-imports. |
| **6. Classes, Functions, Imports & Data** | Every `.py`, `.js`, `.jsx`, `.ts`, `.rs`, `.swift`, `.kt`, `.cpp` module | One cohesive responsibility per file/class/function; acyclic imports; shallow nesting + early returns; isolate external libraries (`sympy`, `torch`, `llama.cpp`, `stripe`) behind adapters. |
| **7. Frontend & Native Applications** | `portal/web/src/{apps,components,nav,pages,styles,utils}/`, `portal/app/apple/*`, `portal/app/android/SymonTV`, `portal/design/symon-design-tokens.json` | Separate routing/shells, reusable primitives, domain cards/widgets, network clients, and shared design tokens; keep mobile parity (`390px`+) and token coherence across React & SwiftUI/Kotlin. |
| **8. Testing, Packaging & Deploy** | `tests/`, `training/test_all.py`, SDK tests, `scripts/deploy-react-flask.sh`, `scripts/rollback-react-flask.sh`, `scripts/install_ios_portfolio.sh`, `scripts/symoncloud_storage.sh` | Hermetic temp fixtures (zero live DB mutation); reproducible build/deploy scripts with rollback & disk guards (`exit 75`); tests validate real contracts cleanly. |

---

## 2. Canonical Ownership & Dependency Direction

Code and data dependencies MUST flow in one predictable, acyclic direction:

```text
Entrypoints & Transport   (Makefile, scripts, app.py routers, flask_app.py, App.jsx, @main)
        |
        v
Orchestration & Use-Cases (open_mcp_orchestrator, first_party_registry, workflow coordinators)
        |
        v
Domain & Compute Engines  (engine/app/{ravencalc,sigils,streamer,voice,live,mining,remix},
        |                  engine/training/*, SymonKit/bridges/sdks/ UI models)
        v
Adapters & Persistence    (auth_hook, billing_hook, backup_hook, cpp_stdio_client, symoncloud_storage)
        |
        v
External & Upstream       (engine/cpp/src/llama.cpp, SQLite WAL, MinIO S3, Stripe API, node_modules)
```

### Strict Zone Boundaries
1. **`engine/` NEVER imports `portal/` or `bridges/`.** *(Keep cross-zone transport IPC in [`shared/ipc/`](../../../shared/ipc/) below both zones rather than introducing backward imports like legacy `webhook_edge.py -> portal.stdio_bridge`.)*
2. **`portal/` NEVER imports `engine/` Python internals.** Local engine calls cross `symon-api.sock` (`0600`), `stdio`, or HTTPS cleanly.
3. **`bridges/` communicate over documented SDK/IPC/HTTP contracts.** MCP servers (`bridges/mcp-inputs/`, `bridges/mcp-outputs/`) wrap external/local capabilities without pulling internal business logic out of `engine/` (keep internal engineering MCPs in `platform/mcp/` strictly separated from customer Open MCP).
4. **Canonical Source of Truth:** Never duplicate config or model definitions across zones (e.g., eliminate copies like `engine/api/{config_322m,transformer_322m}.py` vs `engine/training/transformer_torch/` rather than letting two versions drift).
5. **Upstream Preservation:** Never arbitrarily restructure or edit third-party/upstream trees (`engine/cpp/src/llama.cpp`, `.venv/`, `node_modules/`, Gradle caches). Wrap them with thin first-party adapters (`apply_symon_arch.py`, `symon_stdio.cpp`, `symbolic.py`).

---

## 3. Procedure (Run Before & During Any Change)

### Phase A — Pre-Code Placement (Mandatory Before Writing New Code)
1. **Check Existing Inventory:** Search [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../../../docs/ARCHITECTURAL-COVERAGE-REGISTER.md), [`PROJECT-MAP.md`](../../../PROJECT-MAP.md), [`engine/app/`](../../../engine/app/), [`SymonKit`](../../../portal/app/apple/SymonKit/), [`bridges/sdks/`](../../../bridges/sdks/), and [`portal/web/src/components/`](../../../portal/web/src/components/). Confirm no reusable module already solves the need.
2. **Assign Permanent Home & Owner:** State which layer and directory owns the new code permanently:
   - Domain compute or vertical capability -> `engine/app/<domain>/` + `first_party_registry.py`
   - Cross-zone IPC transport primitive -> shared transport layer (do not bury UI-independent IPC inside `portal/`)
   - FastAPI HTTP route group -> cohesive `APIRouter` module mounted in `engine/api/app.py` (never append new feature endpoints directly into multi-thousand-line monoliths)
   - React feature card/panel -> `portal/web/src/components/` + `portal/web/src/apps/registry.js` (keep `pages/*` thin containers)
   - Training architecture vs run script -> `engine/training/<arch>/` vs `training/<model>/`
   - Verification -> scoped test module in `tests/` or subsystem `test_*.py`
3. **Verify Contract Impact:** Confirm whether external routes, payloads, SSE event frames, CLI flags, or SDK types remain 100% backward-compatible.

### Phase B — Top-Down Functional Decomposition (During Refactoring or Implementation)
1. **Start at the Boundary:** Identify entry points and split transport wiring (`APIRouter`, Flask proxy, CLI parser, React page props) from orchestration and pure domain logic.
2. **Split Oversized Units by Cohesion, Not Arbitrary Line Count:**
   - Extract self-contained sub-routers / domain services / React subcomponents / stylesheet partials only along real ownership boundaries.
   - Replace parallel `if/elif` chains with declarative registries or dispatch tables (as in `engine/app/ravencalc/ravencalc.py` `OPERATIONS`, `engine/app/first_party_registry.py`, and `portal/web/src/apps/registry.js`).
   - Keep external public symbols re-exported cleanly at the facade (`app.py`, `__init__.py`, `index.js`) so callers and tests do not break during incremental decomposition.
3. **Trace Readability:** A reader should trace `Entry -> Guard/Auth -> Domain Call -> Response` in one pass without hunting through circular imports or side-effect globals.

### Phase C — Temporary Scaffolding Discipline
Whenever transitional code is genuinely needed during a multi-step migration (compatibility shim, dual-route alias, temporary fallback, migration adapter):
1. Mark it visibly at creation:
   ```text
   # TEMP-SCAFFOLD(owner=<role>, exit=<concrete removal condition>): <why needed>
   ```
2. Log it in [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../../../docs/ARCHITECTURAL-COVERAGE-REGISTER.md) under the owning component.
3. Reconcile or delete the scaffold before closing any production release milestone. Unmarked or indefinite scaffolding fails architectural acceptance.

### Phase D — Architectural Acceptance Gate (In Addition to Functional Tests)
Passing unit, integration, or browser tests alone does **not** constitute acceptance. Before reporting completion, verify **all six checks**:
1. **Permanent Placement:** Every created/modified file sits in its rightful long-term directory and layer.
2. **Decomposition & Readability:** No unrelated responsibilities were appended to existing monoliths; functions have shallow nesting and clear failure paths.
3. **Dependency Direction:** Zero new backward imports (`engine -> portal`, `engine -> bridges`, `UI -> engine internals`, domain -> external lib without wrapper).
4. **No Duplicate Truth:** Shared constants, tokens, models, schemas, or helpers were reused rather than cloned.
5. **Scaffolding Reconciled:** Zero orphaned workarounds, dead shims, or untracked temporary helpers remain.
6. **Contracts & Register Preserved:** External APIs/UI routes still pass regression tests, third-party trees remain untouched, and [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../../../docs/ARCHITECTURAL-COVERAGE-REGISTER.md) accurately reflects any structural status changes.

---

## 4. Reconciliation with Existing SyMoNeuRaL Skills & Rules

This skill unifies — and **never overwrites** — the specialized lifecycle skills and rules already active in `SymonStack`:
- [`AGENTS.md`](../../../AGENTS.md): Single authoritative root governance covering business priorities, 30 TB SymonCloud storage policy, autonomous vs manual approval boundaries + Sections 5–6 linking architecture & checkpoint rules.
- [`symoneural-progressive-development`](../symoneural-progressive-development/SKILL.md) & [`.agents/rules/git-checkpoints.md`](../../rules/git-checkpoints.md): Mariya's 9-step progressive development & architectural reconciliation cycle, cross-language implementation conventions, and contemporaneous per-task Git checkpoints.
- [`architecture-selection`](../../../platform/skills/architecture-selection/SKILL.md): Runtime & IPC transport selection (`stdio` / `0600` UDS vs HTTPS) — governs *transport choice*; `symoneural-architecture` governs *internal structural decomposition & ownership across all layers*.
- [`existing-source-reuse`](../../../platform/skills/existing-source-reuse/SKILL.md): Component lookup across `SymonKit`, `bridges/sdks/`, `engine/app/`, `symon-studio`.
- [`api-creation-and-integration`](../../../platform/skills/api-creation-and-integration/SKILL.md) & [`frontend-design-and-ui`](../../../platform/skills/frontend-design-and-ui/SKILL.md) & [`native-mobile-dev`](../../../platform/skills/native-mobile-dev/SKILL.md): Apply domain-specific patterns cleanly inside the boundaries defined here.
- `~/.agents/skills/placement-triage/SKILL.md` & `copyleft-trace/SKILL.md`: Licensing/repository placement stays authoritative for legal boundaries (`SymonSayDistribute` vs `SymonSayOSS`).

---

## 5. Verification Steps

Run these checks to verify rule/skill discovery, architectural conformance, and non-regression:

```bash
# 1. Verify architectural rule, skill, coverage register & governance tests
PYTHONPATH=/home/google/SymonStack /home/google/SymonStack/.venv/bin/python -m unittest -v tests/test_architecture_governance.py

# 2. Verify engineering platform registries, agents (23) & lifecycle skills (20) remain intact
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/scripts/engineering_preflight.py --json
PYTHONPATH=/home/google/SymonStack /home/google/SymonStack/.venv/bin/python -m unittest -v tests/test_engineering_platform.py

# 3. Verify Antigravity cross-model discovery of the always-on rule & skill
agy -p --model claude-sonnet-5-5-low "Confirm active workspace architectural rule and skill"
agy -p --model gemini-4-hydrogen-low "Confirm active workspace architectural rule and skill"
```

---

## Functional Ownership Precedence & Root Boundaries

- **Functional Ownership > Initiative Grouping:** Never create a parallel top-level or nested feature stack (e.g., `<initiative>/{engine,api,services,tests,docs}/`) simply because work arrived as a separate project, initiative, or prompt.
- **Map Capabilities onto SymonStack's Authoritative Layers:**
  - Domain engines/capabilities -> `engine/app/<domain>/` or `engine/<domain>/` (e.g., `engine/learning/` or `engine/app/learning/`)
  - HTTP/SSE/UDS routes & contracts -> `engine/api/routes/` (or dedicated service endpoint modules under `engine/api/`)
  - Zone-neutral pure logic/helpers -> `shared/`
  - Web UI views & styles -> `portal/web/src/` organized by UI concern (not rollout wave)
  - Verification -> `tests/` (unless an independent package owns its isolated test target)
  - Documentation -> `docs/<domain>/`
- **Preserve Justified Independent Boundaries:** Keep genuinely standalone packages, upstream mirrors, and native app targets intact when separate build toolchains, distribution artifacts, or third-party licenses require boundary isolation (`engine/cpp/src/llama.cpp/`, `portal/app/apple/*`, `portal/app/android/SymonTV/`, `bridges/sdks/*`, `bridges/mcp-inputs/symon-{trade,weather}/`, and standalone-packaged `engine/app/remix/`).
