---
name: symoneural-progressive-development
description: >-
  Permanent SyMoNeuRaL methodology for incremental software development paired with continuous architectural reconciliation and contemporaneous Git checkpoints. Codifies Mariya's 9-step progressive coding sequence across every language, framework, OS, and hardware target (Python, C/C++, JS/TS, Swift/SwiftUI, Kotlin/Java, APIs, AI/ML, embedded/OS, DBs, Shell) alongside symoneural-architecture.
license: SymonSaysLLC Proprietary License 1.0
---

# SyMoNeuRaL Progressive Development & Continuous Architectural Reconciliation

Pairs dynamically with [`.agents/skills/symoneural-architecture/SKILL.md`](../symoneural-architecture/SKILL.md), the always-active architectural rule [`.agents/rules/architecture.md`](../../rules/architecture.md), and the checkpoint rule [`.agents/rules/git-checkpoints.md`](../../rules/git-checkpoints.md).

> **Core Premise:** Never assume the location where code was initially prototyped is its correct permanent home. **Architecture must govern implementation, not the reverse.** Do not invent extra architectural tiers merely to excuse misplaced code.
> **Functional Ownership Rule:** Functional ownership takes precedence over feature or initiative grouping across every subsystem (`training`, `learning`, `inference`, `image generation`, `coding`, `RavenCalc`, `storage`, `MCP`, `hardware integration`, etc.). Extend established root layers (`engine/`, `portal/`, `shared/`, `bridges/`, `training/`, `platform/`, `scripts/`, `tests/`, `docs/`, `systemd/`, `firmware/`, `.agents/`) rather than spawning parallel feature hierarchies—while preserving genuinely independent packages, native apps, and upstream trees.

---

## 1. The 9-Step Progressive Development & Continuous Reconciliation Cycle

Apply this 9-step progressive sequence (operationalizing **Mariya's incremental programming discipline** together with SyMoNeuRaL architectural ownership) on **every** feature, refactor, bug fix, or integration across all languages and runtimes:

1. **Identify Primary Operation & Ownership:** State the single cohesive responsibility being built or repaired, its permanent owner layer (`engine/`, `portal/`, `shared/`, `bridges/`, `training/`, `platform/`, `scripts/`, `tests/`), explicit inputs, outputs, failure modes, and forbidden dependencies before writing code.
2. **Define External Interface & Skeleton First:** Author public APIs, protocol schemas, Pydantic/DTO types, function signatures, CLI flags, or component props at the boundary before implementing internals (top-down contract first).
3. **Establish a Working Execution Baseline:** Stand up a minimal runnable baseline (compilable module, router wiring, health check, or failing unit test) so every subsequent increment executes against a live or hermetic baseline.
4. **Frame Control Flow & Lifecycle Boundaries:** Place auth guards, rate/token reservations, error propagation, timeouts, concurrency locks, and RAII/`try..finally`/`trap` teardown explicitly around the execution boundary rather than inside core math or UI widgets.
5. **Explore & Implement Operations in Isolation:** When solving complex algorithmic, PyTorch/SymPy, CUDA, or protocol logic bottom-up, build and test focused inner helpers in isolation with explicit pure inputs and deterministic outputs.
6. **Pass Explicit Intermediate Data Structures:** Connect operations with explicit typed intermediate data structures (`dataclass`, `BaseModel`, `struct`, TypeScript interfaces) instead of mutating shared globals, module state, `sys.modules` aliases, or opaque dictionaries.
7. **Wire Acyclic Dependencies & Explicit Injection:** Connect steps into one readable forward pipeline (`Entry/Route -> Guard -> Orchestrate -> Domain/Engine -> Persistence/External Adapter -> Response`), injecting clients or dependencies explicitly from composition roots (`engine.api.app`, `portal.flask_app`).
8. **Complete Sequence & Reconcile Permanent Architectural Location:** Once the end-to-end flow operates cleanly, **Audit Permanent Scope**: relocate any route, hook, trainer, utility, or test out of exploratory/wrong layers (`engine/app/*/routes.py` -> `engine/api/routes/`, `training/engines/` -> `engine/training/` + `engine/learning/`, `engine/app/*/test_*.py` -> `tests/apps/`), reconcile all callers, and strip temporary shims/`# TEMP-SCAFFOLD(...)` bridges & duplication.
9. **Record a Contemporaneous Local Git Checkpoint:** Verify syntax/imports/targeted tests for the slice, inspect `git diff --cached --stat`, stage **only** the task's explicit paths (`git add -- <paths>`), and commit immediately (`git commit`) per [`.agents/rules/git-checkpoints.md`](../../rules/git-checkpoints.md).

---

## 2. Cross-Language & Cross-Platform Applicability

Apply this 9-step structural discipline while respecting each language's native idioms — **never wrap 20-line scripts in gratuitous abstractions**; separate boundaries strictly at real ownership, transport, or IO seams:

| Domain | Ownership & Structural Guidance | Practical Guardrails |
| :--- | :--- | :--- |
| **Python** | Canonical packages (`__init__.py` explicit exports), narrow modules (`<= ~400` lines), dataclasses/Pydantic DTOs at boundaries, explicit constructor/parameter DI (`Depends`), decorators only for cross-cutting routing/auth, zero module-import side effects. | Never split across packages with `sys.path` or `sys.modules` aliasing hacks; wrap `sqlite3`/`sympy`/`torch` inside dedicated adapters; enforce acyclic imports. |
| **C / C++** | `.h`/`.hpp` declares minimal POD/struct + opaque handle contracts; `.cpp` translation units own CUDA context, RAII (`std::unique_ptr`), and scoped teardown; adapters (`symon_stdio.cpp`) marshal JSON at boundary without mutating upstream `engine/cpp/src/llama.cpp`. | Never leak internal ggml/llama structs into transport headers or mix HTTP routing inside C++ inference loops. |
| **JavaScript / TypeScript** | Shared DTOs/API clients (`utils/`, `apps/registry.js`), custom state hooks (`hooks/use*`) for network/stream orchestration, focused JSX views, modular CSS partials cleanly imported by `apple-dark.css` / `main.jsx`; clean effect/listener teardown. | Never compute token billing or pricing inside React components; never leave dead routes/views inside `useEffect` blocks. |
| **Swift / SwiftUI** | `SymonKit` package defines DTOs (`Codable`, `Sendable`), endpoints, design tokens (`SymonDesignTokens`), and `URLSession` SSE transport (`SymonTransport`); app targets separate `@Observable` stores from pure SwiftUI views & `@main` bootstrap. | Guard platform-specific UI frameworks cleanly (`#if canImport(PhotosUI)`) around full types/properties; run `swift test --scratch-path /tmp/...` to avoid dirtying repo trees. |
| **Kotlin & Java** | Clean package slices (`model/`, `data/`, `ui/`, `theme/`); immutable data classes, ViewModel state holders separated from `Activity`/Composable views; explicit Gradle version catalogs. | Keep Android/TV lifecycle (`MainActivity`, `onStop`/coroutines) isolated from JSON parsing and HTTP serialization clients. |
| **APIs & Distributed Systems** | Thin canonical composition root (`engine.api.app` / middleware / `include_router`); separate Pydantic request/response schemas (`engine/api/schemas.py`), auth/rate-limit `Depends` guards (`dependencies.py`), idempotent billing, and domain `APIRouter` modules (`engine/api/routes/*.py`). | Keep domain logic in `engine/app/` completely free of FastAPI `Request`/route coupling and reverse guard-callback globals (`set_request_guard`). |
| **AI / ML** | Model architectures & trainers live under `engine/training/<arch>/`; live teaching, capacity monitoring, & multimodal learning live under `engine/learning/`; `training/` holds strictly datasets, `recipe.json`, checkpoints, evals, and GGUF exports. | Keep ONE canonical model/config module (no forked `config_322m.py` copies inside `engine/api/`); keep GPU lease (`gpu_changer.py`) isolated from trainer math. |
| **Embedded & OS (Linux / Yocto)** | License-clean split between GPL-2.0 BSP/kernel/U-Boot layers (`firmware/symon-mining-os/`) and proprietary fleet/profitability control (`engine/app/mining/`); explicit hardware specs separated from telemetry pollers & HTTP routes. | Build ISOs/Yocto/BitBake images strictly in isolated containers/workdirs; never mix privileged flash commands into unauthenticated HTTP handlers. |
| **Databases** | Cohesive repository/DAO layer owning schemas, idempotent migrations, `PRAGMA journal_mode=WAL` + `foreign_keys=ON`, atomic `BEGIN IMMEDIATE` token debits, and online `sqlite3.Connection.backup()` verification. | Never copy live SQLite files raw or interleave SQL cursors inside HTTP SSE streaming generators or Stripe webhook verification. |
| **Shell & Automation** | Shared library functions (`scripts/lib/*.sh`), `set -euo pipefail`, `trap cleanup INT TERM EXIT`, `--dry-run` modes, and disk/cgroup guards (`symoncloud_storage.sh guard`) before destructive actions. | Keep cron/deploy orchestrators declarative; delegate heavy checks into shared testable helpers. |

For detailed exploratory-to-reconciled before/after code shapes across all 10 domains, consult [references/cross-language-examples.md](./references/cross-language-examples.md).

---

## 3. Repository Refactoring Execution Rules

When applying continuous reconciliation across `SymonStack`:
1. **Work Root-Outward:** Stabilize canonical package entrypoints & shared transport first -> API routers & `engine/api/hooks/` services -> `engine/training/`, `engine/learning/`, `engine/app/` domain isolation -> `bridges/` -> `training/` recipes/evals -> `portal/web/` & native UIs -> `scripts/`, `tests/`, `docs/ARCHITECTURAL-COVERAGE-REGISTER.md`.
2. **Verify Before Removing Duplicates:** Hash/diff candidate duplicates first (`sha256sum` / `diff`); reconcile behavioral parity explicitly rather than deleting blindly.
3. **Preserve Contracts & Live Safety:** Preserve all public routes (adding `301` redirects like `/ravencalc` -> `/calculate/` when canonicalizing paths), SSE schemas, `/api/*` endpoints, CLI flags, Zone 0 data (`engine/api/data/`, `/MinIO/`, `.git/objects/pack/tmp_pack_*`), and upstream trees (`engine/cpp/src/llama.cpp/`). Never weaken existing tests to pass.
4. **Separate Implementation Checkpoints from Release:** Commit locally per cohesive step; run fast syntax/import/unit sanity checks per commit; leave remote `git push`, branch merge, and live service deployment to the explicit validation phase.

---

## 4. Verification Checklist (Per Development Increment)

```bash
# 1. Verify clean syntax & canonical package importability without aliasing hacks
/home/google/SymonStack/.venv/bin/python -m py_compile <changed_py_files>

# 2. Verify targeted governance / unit checks for the refined slice
PYTHONPATH=. /home/google/SymonStack/.venv/bin/python -m unittest -v <targeted_tests>

# 3. Inspect exact staged diff before contemporaneous commit
git diff --cached --stat && git status --short
git commit -m "<type>(<scope>): <concise architectural change>"
```
