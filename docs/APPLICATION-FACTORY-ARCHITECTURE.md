# SyMoNeuRaL Application Factory Architecture

Scalable, bounded software engineering architecture for creating, validating, packaging, and maintaining applications across 12 computing archetypes without duplicating core infrastructure.

---

## 1. End-to-End Application Lifecycle (12 Stages)

```text
1. Idea ─▶ 2. Specification ─▶ 3. Architecture ─▶ 4. Source Reuse ─▶ 5. Implementation ─▶ 6. Build
   ▲                                                                                         │
12. Maintenance ◀─ 11. Distribution (Approved) ◀─ 10. Founder Gate ◀─ 9. Packaging ◀─ 8. Security ◀─ 7. Test
```

1. **Specification (`spec-and-requirements`):** Problem, audience, monetization parity (`$9/$24/$59` tokens vs standalone utility), license check, acceptance criteria.
2. **Architecture & Reuse (`architecture-selection`, `existing-source-reuse`):** Select archetype from [`platform/factory/archetypes.json`](../platform/factory/archetypes.json); bind existing shared SymonStack core (`platform/factory/component-registry.json`) rather than spawning isolated auth/billing/DB silos.
3. **Isolated Implementation & Build:** Allocate temporary git worktree or `/home/google/SymonBuilds/` workspace; pass `scripts/symoncloud_storage.sh guard --needed-gb <N>` (exit `75` if local NVMe drops below threshold).
4. **Verification Gates (All Required):**
   - Automated unit/integration/SDK tests (`0` relaxed assertions).
   - Security & provenance (`placement-triage`, `copyleft-trace`, secret scan, SSRF check for any network code).
   - Release build + SHA-256 verification + SPDX SBOM readiness.
5. **Packaging, Approval & Distribution:** Push versioned artifact to `symoncloud:SymonDev/` with `restore-test`, log candidate in [EXECUTIVE-DASHBOARD.md](EXECUTIVE-DASHBOARD.md), and pause cleanly before external store/domain publishing (`auto_publish: false`).

---

## 2. Architecture Rules for Million-Project Scalability

- **Single Shared Core API & Wallet:** Generated apps plug in as modular `engine/app/<module>/` routers or lightweight clients consuming SymonStack's unified FastAPI auth (`auth_hook.py`), atomic token billing (`billing_hook.py`), queue guard (`queue_guard.py`), and `Symon 27B` UDS/stdio inference. Never stand up separate auth DBs or Stripe webhooks per app.
- **Deduplicated Shared Dependencies:** Store shared `node_modules` (Vite/React), Python `.venv` wheels (`uv` content-addressable cache), SwiftPM `SymonKit`, and Rust target caches on local NVMe (`/home`), rather than cloning 500 MB dependency trees into millions of app folders.
- **30 TB SymonCloud Long-Term Tier + Ephemeral Workers:** `[Estimate]` Keeping ~0.5–4.0 MB final release bundles + metadata in content-addressed SymonCloud folders fits **~1,000,000 lightweight apps (~0.5–4.0 TB)** comfortably inside the 29.277 TiB free pool on `symoncloud:`, whereas cloning raw `node_modules`/`.venv` per app (~300+ TB) would overflow local and cloud capacity.
- **Bounded Parallel Workers (`queue` + `guard`):** Ephemeral build workers claim queued jobs, check `symoncloud_storage.sh guard`, compile in isolated Podman/worktree dirs, push verified outputs to SymonCloud, run `restore-test`, and purge temp scratch cleanly.
- **Quality Over Volume Gate:** Replicative/low-value spam apps are prohibited; every public release candidate requires unique customer utility and explicit founder sign-off.

---

## 3. Supported Archetypes (`platform/factory/archetypes.json`) & Measured Pilots

All 12 archetypes are defined cleanly in [`platform/factory/archetypes.json`](../platform/factory/archetypes.json) with starter scaffolding via [`platform/factory/scaffold.py`](../platform/factory/scaffold.py).

| Pilot Measured (`2026-12-12`) | Archetype | Command Executed | Real Duration | Real Artifact Size |
| :--- | :--- | :--- | ---: | ---: |
| `web_react_vite_build` | `web` / `pwa` | `node ./node_modules/vite/bin/vite.js build --outDir <tmp>` | **1.223 s** | React 19 SPA bundle |
| `python_sdk_unit` | `developer-sdk` | `.venv/bin/python -m unittest test_python_sdk.py` | **2.124 s** | Python 3.13 SDK |
| `typescript_sdk_native` | `developer-sdk` | `node --experimental-strip-types --test sdk.test.ts` | **1.700 s** | TypeScript SDK |
| `rust_sdk_release_test` | `cli` / `developer-sdk` | `cargo test --release` (`bridges/sdks/rs`) | **1.642 s** | Rust native binary |
| `swift_symonkit_tests` | `ios-ipados` | `swift test` (`SymonKit` 10/10 passed) | **2.838 s** | Shared Apple library |
| `ios_ravencalc_release` | `ios-ipados` | `xtool dev build --configuration release --sign --ipa` | **2.14 s** build (`0.24 s` check) | **1,071,149 B** signed IPA |
| `ios_symoneural_release` | `ios-ipados` | `xtool dev build --configuration release --sign --ipa` | **17.15 s** | **3,054,655 B** signed IPA |
| `ios_symoncontrol_release` | `ios-ipados` | `xtool dev build --configuration release --sign --ipa` | **22.08 s** | **3,847,125 B** signed IPA |
| `android_symontv_apk` | `android-tv` | Gradle / Compose build (`SymonTV.apk`) | Existing archive | **2,358,489 B** APK |
