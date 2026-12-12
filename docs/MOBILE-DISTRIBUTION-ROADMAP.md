# SyMoNeuRaL Apple App Store & Google Play Distribution Roadmap

Establishes end-to-end native mobile build, signing, QA, compliance, and release-staging workflows for **iOS / iPadOS** and **Android / Android TV** while enforcing a hard gate: **never auto-publish externally without explicit founder authorization.**

---

## 1. Apple (iPhone & iPad) Pipeline

### Verified Linux Cross-Build & Provisioning Environment
- **Active Workspace & Shared IP:** `.worktrees/dev-apps/portal/app/apple/SymonKit` (`SymonKit` + `SymonInference`), apps `SyMoNeuRaL` (`com.symonsays.symoneural`), `RavenCalc` (`com.symonsays.ravencalc`), `SymonControl` (`com.symonsays.control`, internal ops only — NOT for public App Store).
- **Toolchain (`verified_live`):** Swift 6.4 (`~/.local/share/swiftly/`), Darwin cross-SDK artifactbundle, `/usr/local/bin/xtool 1.20.1`, ASC key `L285RPSHM5`, `libimobiledevice` (`idevice_id`, `ideviceinfo`, `ideviceinstaller`).
- **Unified Local Script:** [`scripts/install_ios_portfolio.sh`](../scripts/install_ios_portfolio.sh) builds Release signed `.ipa`s, validates `_CodeSignature` + `embedded.mobileprovision` + Mach-O `arm64`, protects existing app data/settings, installs per-app safely, and verifies installed versions.

### Escalation to Authorized macOS / Xcode Runner (TestFlight & App Store)
Because `xcodebuild`, iOS Simulator, Asset Catalog (`Assets.xcassets`) binary `.car` compilation, StoreKit Test configuration, and App Store Connect `altool`/`xcrun notarytool` require macOS:
1. Develop and validate all Swift code & unit tests (`SymonKitTests`) daily on Debian Linux via `xtool`.
2. Sync tagged Release commit cleanly to an authorized macOS CI/Mac mini runner with Apple Developer Program paid membership (`BRQ-01`, $99/yr).
3. Archive (`xcodebuild archive` -> `.xcarchive`) using paid App Store distribution profile + upload cleanly to **TestFlight Internal -> External Beta** before submitting **App Store Review**.

### Compliance & App Review Hard Checklist (`platform/mobile/apple-appstore-checklist.json`)
- **Privacy Manifest (`PrivacyInfo.xcprivacy`):** Already present in `Symoneural` and `SymonControl` (`CA92.1` UserDefaults, collected email linked/non-tracking); add matching `PrivacyInfo.xcprivacy` to `RavenCalc` before App Store submission.
- **In-App Purchases (`StoreKit 2`):** Any digital AI token packs sold inside the public iOS App Store build MUST evaluate StoreKit 2 compliance vs Reader/web rules (`BRQ-01`); reconcile StoreKit 2 JWS transactions cleanly with existing `billing_hook.py` token ledger (`Symon 27B` `$9/$24/$59` equivalents).
- **Account Deletion:** In-app user account deletion UI & verified server purge/anonymization required before public App Store submission (`Symoneural` customer accounts).
- **Accessibility & UX:** Dynamic Type, VoiceOver labels, 44pt minimum tap targets, dark/light contrast, no placeholder tabs (`SymonSays` excluded).

---

## 2. Android & Android TV Pipeline

### Verified Linux Native SDK & Gradle Baseline
- **Toolchain (`verified_installed`):** `android` CLI `1.1.17123800`, OpenJDK `21.0.13`, `adb 1.0.41`, Android SDK Build-Tools `35.0.1` & `36.0.0`, Platforms `android-35` & `android-36`, Compose BOM + Kotlin (`portal/app/android/SymonTV/`).
- **Existing Verified Artifact:** `/home/google/SymonBuilds/SymonTV.apk` (`2,358,489` bytes, `com.symonsays.tv` `v1.0.0`, mirrored & SHA-256 verified on `symoncloud:SymonDev/apps/android/SymonTV/v1.0/SymonTV.apk`).

### Staged Android & Google Play Workflow (`platform/mobile/google-play-checklist.json`)
1. **Shared Foundation:** Extract shared REST/SSE Kotlin multiplatform or modular Android core library (`SymonAndroidKit`) paralleling Swift `SymonKit` for `SyMoNeuRaL` Android + `SymonTV`.
2. **Build & Test:** Run `./gradlew test assembleRelease bundleRelease` (generates `.apk` + `.aab`) and test via `adb` on physical devices + KVM Android Emulator when AVD images are staged (`needed-gb 15`).
3. **Signing & Secrets:** Configure Play App Signing upload keystore strictly outside Git and outside general SymonCloud (`~/.config/symon-android/`, mode `0600`).
4. **Google Play Tracks:** Generate Play Store Data Safety CSV, Target API 35/36 compliance, Play Billing alignment if purchasing tokens in-app, and upload `.aab` **ONLY to Internal Testing track** (`status: draft`) via Play Developer API v3 after Garrett & Ben approve **$25 Play Developer registration**.
5. **Controlled Rollout Gate:** Internal -> Closed Alpha -> Staged Production Rollout (`5% -> 25% -> 100%`), never automatic 100% release without explicit human confirmation.
