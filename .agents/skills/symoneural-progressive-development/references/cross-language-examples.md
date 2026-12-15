# Cross-Language Progressive Reconciliation Reference

Concrete before/after transformations aligned with Mariya's 9-step progressive cycle in [SKILL.md](../SKILL.md) across all 10 SymonStack domains. Keep helpers proportional to real boundaries — never wrap trivial 10-line scripts in boilerplate.

---

## 1. Python (Canonical Package Entrypoint & Pure Domain Separation)

- **Exploratory / Before (Steps 1–4 draft inside mixed tree):**
  `engine/app/ravencalc/routes.py` defines FastAPI routes, holds a mutable `_REQUEST_GUARD` global populated via `set_request_guard(...)` from `engine/api/app.py`, and `app.py` inserts `engine/api` onto `sys.path` + aliases `sys.modules["app"]`.
- **Reconciled / After (Steps 6–8 permanent ownership):**
  ```python
  # engine/api/routes/ravencalc.py (Boundary owns HTTP + Depends auth guard)
  from fastapi import APIRouter, Depends, HTTPException, Request
  from engine.api.dependencies import get_ravencalc_guard
  from engine.app.ravencalc.engine import compute_expression

  router = APIRouter(prefix="/api/ravencalc", tags=["ravencalc"])

  @router.post("/compute")
  async def ravencalc_compute(
      body: RavenCalcComputeBody,
      request: Request,
      _guard: None = Depends(get_ravencalc_guard),
  ):
      return compute_expression(body.expression, mode=body.mode)
  ```
  `engine/app/ravencalc/` stays pure SymPy domain computation with zero FastAPI imports; `shared/ipc/` & `engine/api/stdio_server.py` import `engine.api.app` directly (no `sys.modules["app"]` hack).

## 2. C / C++ (`engine/cpp/`)

- **Before:** Mixing raw `llama_context*` pointers, JSON parsing, and stdout locking inside `main()` makes lifetime cleanup fragile and leaks upstream `ggml` headers into callers.
- **After:** Narrow header `symon_stdio_types.h` defines plain request/response structs; `symon_stdio.cpp` wraps `llama_model` / `llama_context` in RAII `std::unique_ptr` deleters, validates NDJSON frames cleanly at the boundary, and leaves upstream `engine/cpp/src/llama.cpp/` untouched.

## 3. JavaScript / TypeScript (`portal/web/` & `bridges/sdks/ts/`)

- **Before (`App.jsx` routing drift + misplaced JSX inside effect):**
  ```jsx
  useEffect(() => {
    } else if (route.page === "ravencalc") {
      viewNode = <RavenCalcPage />; // Bug: JSX inside side-effect skips <title> update!
    }
  }, [route]);
  ```
- **After (Clean separation of pure route parser, effect lifecycle, and thin view switch):**
  - `portal/web/src/nav/destinations.js` maps canonical `"/calculate"` (and normalizes legacy `"/ravencalc"`) to `{ page: "ravencalc", view: "calc", activeId: "ravencalc" }`.
  - `useEffect` strictly synchronizes `document.title = "RavenCalc — SyMoNeuRaL"` & `document.body.className`; render switches cleanly on `route.page`. CSS stays split by UI domain (`01`..`06`) rather than historical rollout waves.

## 4. Swift / SwiftUI (`portal/app/apple/`)

- **Before:** Putting `#if canImport(PhotosUI)` only around property declarations inside `@Observable`/`@State` views breaks Swift macro expansion during Linux/xtool iOS cross-compilation when frameworks differ across platforms, or hardcoding `"/ravencalc/"` URLs inside SwiftUI views.
- **After:** Wrap platform UI pickers and helper views inside cohesive `#if canImport(PhotosUI) ... #endif` extensions/components or `SymonKit` protocol abstractions; source endpoints and design tokens strictly from `SymonKit` (`SymonDesignTokens`, `SymonTransport`), and test cleanly with `--scratch-path /tmp/symon-swift-...`.

## 5. Kotlin & Java (`portal/app/android/SymonTV/`)

- **Before:** Executing `HttpURLConnection` calls inside `@Composable` lambdas and embedding JSON key parsing next to Jetpack Compose color definitions.
- **After:** Immutable `@Serializable` / `data class` DTOs in `model/`, async suspend API clients in `data/`, `ViewModel` state holders in `ui/main/`, design tokens in `ui/theme/`, and pure stateless Composables in UI views.

## 6. APIs & Distributed Systems (`engine/api/`, `portal/flask_app.py`, `bridges/`)

- **Before:** `engine/api/webhook_edge.py` importing `portal.stdio_bridge`, and `portal/flask_app.py` duplicating `UnixHttpConnection` sockets across services.
- **After:** Shared transport primitives live below both zones in `shared/ipc/` (`StdioAsgiProxyClient`, `UdsAsgiProxyClient`, `StdioMcpProxyClient`); `portal/flask_app.py` serves public SPA routes (`/calculate/`, with `301` compatibility redirect from `/ravencalc/`) and proxies `/api/*` strictly over `AF_UNIX` `0600` (`symon-api.sock`) or `stdio`, with zero `engine/` Python imports.

## 7. AI / ML (`engine/training/`, `engine/learning/`, `training/`)

- **Before:** Storing neural model definitions & live-teaching code under `training/engines/` while maintaining forked `config_322m.py` / `transformer_322m.py` copies inside `engine/api/`.
- **After:**
  - `engine/training/` owns canonical model architectures & training code (`transformer_torch`, `bitnet_158`, `hybrid_mamba`, `latent_diffusion`, `vision_cnn`, `multimodal_omni`).
  - `engine/learning/` owns live-learning & adaptive capability modules (`live_teach.py`, `capacity_monitor.py`, multimodal learning adapters).
  - `training/` owns datasets, `recipe.json` configs, checkpoints, evals, and GGUF exports cleanly via `sync_artifacts.sh`.

## 8. Embedded & OS (Linux / Yocto — `firmware/symon-mining-os/`, `engine/app/mining/`)

- **Before:** Mixing proprietary fleet ROI calculators with GPL-2.0 kernel/U-Boot build scripts inside the same package directory.
- **After:** Dual-license isolation keeps GPL-2.0 BSP, `.bb` recipes, DTS, and U-Boot FIT artifacts cleanly fenced inside `firmware/symon-mining-os/`, while proprietary miner telemetry & profitability logic live behind clean HTTP/API boundaries in `engine/app/mining/` and `engine/api/routes/mining.py`.

## 9. Databases (`engine/api/hooks/*`, `backup_hook.py`)

- **Before:** Interleaving raw `sqlite3` `UPDATE` queries inside Flask/FastAPI streaming loops without lock ordering, risking torn reads or double debits.
- **After:** Schema setup (`PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`), idempotent `BEGIN IMMEDIATE` debit/refund transactions, and online `sqlite3.Connection.backup()` verification (`PRAGMA quick_check`) live exclusively inside `engine/api/hooks/` repositories.

## 10. Shell & Automation (`scripts/`, `systemd/`)

- **Before:** Copy-pasting identical launch/training/GGUF boilerplates across 20 separate `scripts/symon-*` shell scripts.
- **After:** Reusable helpers in `scripts/lib/*.sh`, single unified `scripts/symon_model_ops.sh` CLI dispatcher, `set -euo pipefail`, `trap cleanup INT TERM EXIT`, `--dry-run` flags, and `symoncloud_storage.sh guard --needed-gb` preflight enforcement.
