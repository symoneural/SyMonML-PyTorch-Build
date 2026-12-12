# SyMoNeuRaL App Portfolio Consolidation & Roadmap

**Isolated Development Branch:** `dev/apple-and-app-portfolio` (worktree `.worktrees/dev-apps/`, separate from production `main`)  
**Verified Date:** 2026-12-12  

---

## 1. Unified Design System

All portfolio subsystems now converge onto the canonical warm-charcoal editorial palette used by the flagship SyMoNeuRaL web interface (`#171715` canvas, `#1e1e1c` surface, `#262623` elevated surface, `#2e2e2a` borders, `#eceae4` warm off-white text, `#a8a49b` muted text, `#2dbe60` emerald accent, `#e5a03c` amber highlight):

- **HTTP / Browser Apps:** `engine/app/shared_theme.py` exposes `SYMON_DESIGN_TOKENS`, `PORTFOLIO_SURFACES`, and `GET /api/apps/theme.css` (`GET /api/apps` now advertises `"theme"` and `"portfolio"` alongside `"schema"`, `"count"`, `"apps"`, `"units"`).
- **Apple / SwiftUI Packages:** `portal/app/apple/SymonKit/Sources/SymonKit/SymonPalette.swift` exports platform-independent RGB/Hex palette constants shared across `Symoneural`, `SymonControl`, `RavenCalc`, and `SymonSays`.
- **Android Compose (`SymonTV`):** `portal/app/android/SymonTV/app/src/main/kotlin/com/symonsays/tv/ui/theme/Color.kt` updated from cool slate (`#090D10`) to warm charcoal (`#171715` / `#1E1E1C` / `#262623` / `#2DBE60` / `#E5A03C`).
- **Standalone HTML Tools:** Updated `engine/app/remix/static/index.html` and `portal/app/apple/SymoNeuralTVRestream/Public/styles.css` cleanly without introducing external CDNs or breaking route invariants.

---

## 2. Complete Portfolio Inventory & Observed Status

| Surface / App | Location | Runtime / Stack | Current Verified Status | Known Gaps / Next Work |
| --- | --- | --- | --- | --- |
| **SyMoNeuRaL (Web)** | `portal/web/`, `engine/api/` | React/Vite + FastAPI (`Symon 27B`) | Production `main` (`a1d049e`), live baselines verified | Approve host hardening & live Stripe credentials before commercial charges |
| **SyMoNeuRaL (iOS)** | `portal/app/apple/Symoneural` | Swift 6 / SwiftUI (`com.symonsays.symoneural`) | `.ipa` (`3.8 MB`) built via `xtool`; public chat/tools/sigils/`/suggest`/account | Add `DELETE /api/auth/me` (Guideline `5.1.1(v)`) and StoreKit 2 IAP (`3.1.1`) before App Store submission |
| **SymonControl (iOS)** | `portal/app/apple/SymonControl` | Swift 6 / SwiftUI (`com.symonsays.control`) | `.ipa` (`4.9 MB` candidate) built via `xtool`; added Admin Console + billing/feedback triage; original `SymonControl.ipa` preserved | Distribute privately via TestFlight Internal / Ad-Hoc only |
| **SymonKit / Inference** | `portal/app/apple/SymonKit` | Swift 6 package | `SymonKitTests`: **10/10 PASS** (`2.13s`), `SymonPalette` added | Keep shared networking/DTO layer single-source across Apple targets |
| **Sigils / Symoji** | `engine/app/sigils/` | Python + CUDA/CPU matte | Integrated into web chat, `Symoneural` iOS photo cutout, & unit suite passing | Complete real-device camera/photo upload QA in TestFlight |
| **RavenCalc** | `engine/app/ravencalc/`, `portal/app/apple/RavenCalc` | FastAPI symbolic math + SwiftUI package | API `/api/ravencalc` verified; SwiftUI `RavenCalcRootView.swift` Swift 6 iOS typecheck OK | Embed `RavenCalcRootView` directly as a utility sheet inside `SyMoNeuRaL` iOS if promoted to customer tier |
| **SymonTV & Streamer** | `engine/app/streamer/`, `portal/app/android/SymonTV` | FastAPI HLS/EPG + Jetpack Compose TV app | `streamer` + `epg` tests run in Python suite (1 skip: `cryptography` absent); `SymonTV` `./gradlew testDebugUnitTest` **BUILD SUCCESSFUL** | Install optional `cryptography` in `.venv` for AES primitive coverage; run APK test on Android TV hardware |
| **Symon Live** | `engine/app/live/` | FastAPI OBS/HLS control | `/api/live/state` route verified in integration test | `verify_bridge.py` requires live OBS v5 WebSocket instance during broadcast test |
| **Symon Voice** | `engine/app/voice/` | Python CPU `whisper-cli` / TTS wrapper | Fail-closed (`503`) verified; `test_voice.py` runs (12 skipped: `whisper-cli` absent at `engine/app/data/whisper/whisper-cli`) | Provision `whisper-cli` + TTS binaries before enabling `VOICE` feature flag |
| **Symon Remix (`symoneural_dj`)** | `engine/app/remix/` | FastAPI gated playlist engine | Intentionally held behind `SYMON_REMIX_ENABLED=1` (`pending_license_confirmation`); UI HTML aligned (`#171715`/`#2dbe60`) | Clean-room rewrite or resolve 7 files with `GPL-2.0-or-later` SPDX tags in `symoneural_dj/` + Spotify Developer Commercial Terms before enabling |
| **SymonSays (Apple)** | `portal/app/apple/SymonSays` | SwiftUI diagnostic shell (`SymonKit`) | Theme aligned; `ContentView.swift` passes Swift 6 iOS typecheck | Keep as thin module-health diagnostic package |
| **SymoNeuralTVRestream** | `portal/app/apple/SymoNeuralTVRestream` | Legacy Swift Hummingbird server | Web assets (`Public/styles.css`) aligned to warm editorial tokens | Superseded in production by `engine/app/streamer`; `Package.swift` mixes Hummingbird `from: "2.0.0"` with removed Hummingbird 1.x `HummingbirdFoundation` product |
