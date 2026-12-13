# Cross-Language Progressive Reconciliation Reference

Concrete idiomatic patterns aligned with [SKILL.md](../SKILL.md) across SymonStack runtimes. Avoid wrapping 20-line scripts in gratuitous abstractions; extract only at real ownership, transport, or IO boundaries.

---

## 1. Python (FastAPI / Domain Engines / Persistence)
- **Correct:** Composition root wires routers (`app.include_router(chat_router)`); domain module owns pure logic (`ravencalc.py`); adapter module owns third-party library details (`symbolic.py` wrapping `sympy`); repository class manages SQLite WAL transactions (`auth_repo.py`).
- **Avoid:** Importing sibling zones via runtime `sys.path.insert` inside reusable modules (`webhook_edge.py` importing `portal.stdio_bridge`) or burying 3,000 lines of Pydantic models, HTTP handlers, and subprocess launches in one file.
- **Migration pattern:** Extract subpackage -> re-export legacy public names in facade during transition -> tag transitional shims `# TEMP-SCAFFOLD(owner=..., exit=...)` -> update all callers -> remove shim.

## 2. C / C++ (`engine/cpp/` & `bridges/sdks/experimental/cpp/`)
- **Correct:** Headers expose minimal POD/struct + opaque handle contracts; implementation `.cpp` owns CUDA context/memory RAII (`std::unique_ptr`, `llama_free` destructors); adapters (`symon_stdio.cpp`) marshal JSON at boundary without modifying upstream `engine/cpp/src/llama.cpp`.
- **Avoid:** Leaking internal ggml/llama structs into transport headers or putting HTTP routing inside inference loops.

## 3. JavaScript / TypeScript (`portal/web/` & `bridges/sdks/ts/`)
- **Correct:** Network & streaming (`utils/api.js`) + custom state hooks (`hooks/useChatStream.js`) feed thin view components (`SymonChatPage.jsx`, `RavenCalcWidget.jsx`); CSS tokens & feature partials stay modular (`styles/tokens.css`, `styles/chat.css`, `styles/ravencalc.css` imported cleanly in `apple-dark.css` / `main.jsx`).
- **Avoid:** Embedding token-pricing math, billing authorization logic, or 5,000-line single-file stylesheets/pages with mixed business logic and DOM state.

## 4. Swift / SwiftUI (`portal/app/apple/`)
- **Correct:** `SymonKit` package defines DTOs (`Codable`, `Sendable`), endpoint constants, token definitions (`SymonDesignTokens`), and `URLSession` SSE client (`SymonTransport`); UI targets declare thin `@Observable` controllers and pure SwiftUI views.
- **Avoid:** Duplicating URL paths, color hex values, or SSE parsers inside individual app screens (`RavenCalcRootView.swift` / `SymonControl`). Always build/test with `--scratch-path /tmp/...` or `/home/google/SymonBuilds/...`.

## 5. Kotlin & Java (`portal/app/android/SymonTV/`)
- **Correct:** Split DTOs (`model/`), JSON parsers & API client (`data/`), `ViewModel` (`ui/main/`), theme tokens (`ui/theme/`), and thin `MainActivity` Compose host.
- **Avoid:** Blocking network IO inside Composable functions or coupling UI themes directly inside serialization classes.

## 6. APIs & Distributed Systems (`engine/api/`, `portal/flask_app.py`, `bridges/`)
- **Correct:** Lower-level shared transport module (`stdio` / `AF_UNIX` `0600` / HTTP pool) shared cleanly underneath both `engine/` and `portal/`; edge routes authenticate (`Depends(...)`), validate (`BaseModel`), reserve tokens atomically, delegate execution, and emit versioned responses/SSE frames.
- **Avoid:** Inward/upward imports from `engine/` -> `portal/`, or `bridges/` reaching into private SQLite DB files.

## 7. AI / ML (`training/`, `engine/api/hooks/cpp_*`)
- **Correct:** Shared model architectures live solely in `training/engines/<arch>/`; training tracks hold declarative `recipe.json` + track orchestration; inference serving uses `cpp_openweight.py` / `cpp_stdio_client.py` / `gpu_changer.py` behind narrow contracts.
- **Avoid:** Forking `config_322m.py` or `transformer_322m.py` into `engine/api/` where hyperparams or layer norms silently diverge.

## 8. Embedded Systems & Linux OS (`platform/linux/`, `docs/mining/`, `engine/app/mining/`)
- **Correct:** License-clean separation between GPL-2.0 BSP/kernel/U-Boot layers (external/OSS tree) and proprietary fleet/profitability services (`engine/app/mining/`); explicit hardware manifest specs cleanly separated from telemetry pollers.
- **Avoid:** Mixing privileged flash/OS provisioning calls into unauthenticated HTTP handlers or compiling firmware in dirty host system paths.

## 9. Databases (`engine/api/hooks/*`, `backup_hook.py`)
- **Correct:** Schema initialization (`CREATE TABLE IF NOT EXISTS ...`), `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `BEGIN IMMEDIATE` atomic token debits, repository methods with pure SQL, and hot `.backup()` verification (`PRAGMA quick_check`).
- **Avoid:** Interleaving raw SQLite cursor logic inside HTTP streaming generators or payment webhook signature verification.

## 10. Shell & Automation (`scripts/`, `systemd/`)
- **Correct:** Shared library functions (`scripts/lib/model_ops.sh`, `scripts/lib/preflight.sh`), `set -euo pipefail`, `trap cleanup INT TERM EXIT`, `--dry-run` modes, and disk/cgroup guards before destructive actions.
- **Avoid:** Copy-pasting multi-hundred-line inline bash blocks across 20 model scripts (`scripts/symon-*`) when shared library functions belong in `scripts/lib/`.
