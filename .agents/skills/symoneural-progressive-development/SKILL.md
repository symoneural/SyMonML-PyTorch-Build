---
name: symoneural-progressive-development
description: >-
  Permanent SyMoNeuRaL methodology for incremental software development paired with continuous architectural reconciliation and contemporaneous Git checkpoints. Use across every language, framework, OS, and hardware target (Python, C/C++, JS/TS, Swift/SwiftUI, Kotlin/Java, APIs, AI/ML, embedded/OS, DBs, Shell) alongside symoneural-architecture.
license: SymonSaysLLC Proprietary License 1.0
---

# SyMoNeuRaL Progressive Development & Continuous Architectural Reconciliation

Pairs dynamically with [`.agents/skills/symoneural-architecture/SKILL.md`](../symoneural-architecture/SKILL.md), the always-active architectural rule [`.agents/rules/architecture.md`](../../rules/architecture.md), and the checkpoint rule [`.agents/rules/git-checkpoints.md`](../../rules/git-checkpoints.md).

> **Core Premise:** Never assume the location where code was initially prototyped is its correct permanent home. **Architecture must govern implementation, not the reverse.** Do not invent extra architectural tiers merely to excuse misplaced code.
> **Functional Ownership Rule:** Functional ownership takes precedence over feature or initiative grouping across every subsystem (`training`, `inference`, `image generation`, `coding`, `RavenCalc`, `storage`, `MCP`, `hardware integration`, etc.). Extend established root layers (`engine/`, `portal/`, `shared/`, `bridges/`, `training/`, `platform/`, `scripts/`, `tests/`, `docs/`, `systemd/`, `.agents/`) rather than spawning parallel feature hierarchies—while preserving genuinely independent packages, native apps, and upstream trees.

---

## 1. The 8-Step Continuous Development & Reconciliation Cycle

Run this cycle on **every** feature, refactor, bug fix, or integration across all languages and runtimes:

1. **Establish Intent & Boundaries:** Define purpose, owner layer, explicit inputs, outputs, failure modes, and allowed dependencies before touching files.
2. **Define Interface / Structural Skeleton First:** Author public types, function signatures, routes, protocols, or config schemas (top-down contract before implementation details).
3. **Explore & Build Operations in Isolation:** Implement cohesive units cleanly (bottom-up exploration when clarifying tricky internals, inside temp/hermetic boundaries or focused helper functions).
4. **Connect Explicit, Traceable Data Flow:** Wire operations cleanly along one readable forward path (`Entry -> Guard/Validate -> Orchestrate -> Domain/Engine -> Persist -> Response`), avoiding hidden global mutation or deep callbacks.
5. **Confirm Permanent Execution Scope & Location:** Cross-check [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](../../../docs/ARCHITECTURAL-COVERAGE-REGISTER.md) to verify the code sits under its rightful zone (`engine/`, `portal/`, `bridges/`, `training/`, `platform/`, `scripts/`, `tests/`).
6. **Relocate, Consolidate & Reconcile Imports:** If exploratory code started inside an entry point, test, or sibling package, move it into its permanent owner module and update all callers cleanly (never leave cross-zone leaks like `engine -> portal`).
7. **Eliminate Superseded Scaffolding & Duplication:** Verify equivalence before removing duplicates, delete temporary helpers or resolve `# TEMP-SCAFFOLD(...)` tags cleanly, and keep external contracts identical.
8. **Create a Contemporaneous Local Git Checkpoint:** Stage **only** the task's files, run fast structural/syntax/import checks, and commit immediately (`git commit`) per [`.agents/rules/git-checkpoints.md`](../../rules/git-checkpoints.md). Never defer commits across multiple tasks.

---

## 2. Cross-Language & Cross-Platform Applicability

Apply structural discipline while respecting native idioms — **do not over-engineer simple scripts or data transforms**:

| Domain | Ownership & Structural Guidance | Practical Guardrails |
| :--- | :--- | :--- |
| **Python** | Packages (`__init__.py` explicit exports), narrow modules (`<= ~400` lines), dataclasses/Pydantic DTOs at boundaries, explicit constructor/parameter DI, decorators only for cross-cutting auth/routing, minimal module-import side effects. | Never split across packages with `sys.path` hacks inside domain libs; wrap `sqlite3`/`sympy`/`torch` inside adapter modules; enforce acyclic imports. |
| **C / C++** | `.h`/`.hpp` declares narrow stable interfaces; `.cpp` hides implementation details in clear translation units; RAII ownership (`std::unique_ptr`, scoped handles), explicit thread/mutex boundaries, isolated CMake/Ninja build rules. | Keep upstream `llama.cpp` untouched (`engine/cpp/src/`); localize SyMoNeuRaL glue inside thin wrappers like `symon_stdio.cpp`. |
| **JavaScript / TypeScript** | Shared DTOs/API clients (`utils/`, `apps/registry.js`), headless hooks (`use*`) for network/state orchestration, stateless/focused JSX views, split CSS partials via `@import` cleanly built by Vite; avoid event-listener leaks. | Never duplicate server business rules or pricing logic in React components; keep UI pages thin shells over domain components/hooks. |
| **Swift / SwiftUI** | Package separation (`SymonKit` core networking/models/tokens, `SymonInference`, app targets); protocol/actor boundaries for async URLSession/SSE clients; Observable view models separated from declarative SwiftUI Views (`@main` thin bootstrap). | Mirror shared colors/spacing tokens from `symon-design-tokens.json`; run `swift test --scratch-path /tmp/...` so repo trees stay artifact-free. |
| **Kotlin & Java** | Clean package slices (`model/`, `data/`, `ui/`, `theme/`); immutable data classes, ViewModel state holders separated from `Activity`/Composable views; explicit Gradle version catalogs. | Keep Android/TV lifecycle (`MainActivity`, `onStop`/coroutines) isolated from parsing and HTTP serialization clients. |
| **APIs & Distributed Systems** | Thin composition root (`app.py` / middleware / router mounting); separate Pydantic request/response schemas, auth/rate-limit dependencies, idempotent billing guards, and cohesive domain `APIRouter` groups; explicit IPC (`UDS`/`stdio`/HTTP) contracts. | Preserve existing HTTP URLs, headers, SSE framing, and response fields identically when decomposing monoliths. |
| **AI / ML** | Separate model definitions (`training/engines/*`) from run/recipe tracks (`training/<model>/recipe.json`), training loops, eval harnesses (`training/evals/`), preprocessing, inference serving wrappers (`cpp_openweight.py`), and prompt/tool orchestration. | Keep ONE canonical model/config module (no diverged duplicates across `engine/` and `training/`); isolate GPU leasing (`gpu_changer.py`). |
| **Embedded & OS (Linux / Yocto)** | Separate hardware abstraction/BSP layers (`meta-*`, device trees, U-Boot configs), daemons/runtime services, systemd unit hardening drop-ins, and image assembly scripts cleanly with explicit license fences (`SymonSayOSS` vs proprietary). | Build ISOs/Yocto/BitBake images strictly in isolated containers/workdirs; never alter host kernel/init outside explicit review. |
| **Databases** | Cohesive repository/DAO layer owning schemas, idempotent migrations, PRAGMA WAL/foreign-key setup, transaction boundaries (`BEGIN IMMEDIATE`), and online `sqlite3.Connection.backup()` snapshotting. | Never copy live SQLite files raw; separate SQL queries cleanly from FastAPI routes and external payment HTTP clients. |
| **Shell & Automation** | Reusable library functions (`scripts/lib/*.sh`), strict `set -euo pipefail`, `trap` cleanup, explicit `--dry-run`/disk guards (`symoncloud_storage.sh guard`), config via env/args, clear exit codes. | Keep top-level cron/deploy scripts declarative orchestrators delegating heavy logic into small testable helpers. |

For detailed concrete code shapes and antipatterns across all 10 domains, consult [references/cross-language-examples.md](./references/cross-language-examples.md).

---

## 3. Repository Refactoring Execution Rules

When applying continuous reconciliation across `SymonStack`:
1. **Work Root-Outward:** Stabilize root composition/shared transport & canonical truths first -> API/engine internals -> `engine/app/` vertical apps & `bridges/` -> `training/` -> `portal/web/` & native UIs -> `platform/`/`scripts/`/`tests/` -> final register update.
2. **Verify Before Removing Duplicates:** Hash/diff candidate duplicates first (`sha256sum` / `diff`); if two copies diverged (such as `engine/api/{config_322m,transformer_322m}.py` vs `training/engines/transformer_torch/`), reconcile behavioral parity explicitly rather than deleting blindly.
3. **Preserve Contracts & Live Safety:** Preserve all public routes, SSE schemas, CLI flags, Python import symbols (via re-exports where callers expect them), Zone 0 data, and upstream code. Never weaken existing tests to make refactoring pass.
4. **Separate Implementation Checkpoints from Release:** Commit locally per cohesive step; run fast syntax/import/unit sanity checks per commit; leave remote `git push`, branch merge, and live service deployment to the explicit validation phase.

---

## 4. Verification Checklist (Per Development Increment)

```bash
# 1. Verify clean syntax & module importability without side-effect crashes
/home/google/SymonStack/.venv/bin/python -m py_compile <changed_py_files>

# 2. Verify targeted governance / unit checks for the refined slice
PYTHONPATH=/home/google/SymonStack:/home/google/SymonStack/engine/api \
  /home/google/SymonStack/.venv/bin/python -m unittest -v <targeted_tests>

# 3. Inspect exact staged diff before contemporaneous commit
git diff --cached --stat && git status --short
git commit -m "<type>(<scope>): <concise architectural change>"
```
