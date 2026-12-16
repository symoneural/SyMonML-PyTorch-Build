# SyMoNeuRaL Apple App Factory — Live Operations Dashboard

- **Updated (UTC):** 2026-12-16T16:11:52Z
- **Control Mode:** `paused` · **Systemd Timer:** `active` (Next run: `-       - Wed 2026-12-16 11:11:50`)
- **Production Guard:** GPU `NVIDIA GeForce RTX 5070 Ti` (`1000/16303 MiB`, `42°C`) · RAM free `89.47 GiB` · Load `1.83` · Disk `GUARD OK: /home=299G /=105G /tmp=48G /SymonCloud=141G (needed=+5G)`
- **Model Quota:** Gemini Weekly `75%` / 5h `100%`
- **Portfolio Metrics:** Researched/Tracked: **9** · In Dev: **1** · Completed: **8** · IPAs Staged: **8** · Queued: **0** · Awaiting macOS Archive: **8** · Automated Pass Rate: **100.0% (40/40)** · SymonCloud Cataloged Artifacts: **127** (`29.277 TiB` free pool)

## Control Commands
```bash
bash /home/google/SymonStack/scripts/symon_app_factory.sh status
bash /home/google/SymonStack/scripts/symon_app_factory.sh pause
bash /home/google/SymonStack/scripts/symon_app_factory.sh resume
bash /home/google/SymonStack/scripts/symon_app_factory.sh stop
bash /home/google/SymonStack/scripts/install_ios_portfolio.sh   # Connect + unlock iPhone 16 Pro and install/update all staged IPAs
```

## Application Catalog

| App | Bundle ID | Status | Version | Tests | Signed IPA | SymonCloud | Monetization & Next Step |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **SyMoNeuRaL** | `com.symonsays.symoneural` | `completed` | `2.0` | SymonKitTests: 10/10 passed | signed_verified | Verified | Multi-platform web/StoreKit 2 token packs ($9/$24/$59) · _Add DELETE /api/auth/me (5.1.1v) + StoreKit 2 + macOS Xcode archive before App Store_ |
| **RavenCalc** | `com.symonsays.ravencalc` | `completed` | `1.0` | SymonKit RavenCalc contract + API 200 OK verified | signed_verified | Verified | Freemium utility / $4.99 Pro offline expansion · _Add offline solver fallback + PrivacyInfo.xcprivacy + macOS Xcode archive_ |
| **SymonControl** | `com.symonsays.control` | `completed` | `1.0` | SymonKit Admin/Ops/Training contract checks passed | signed_verified | Verified | Internal Ops ($0 external billing) · _Internal TestFlight / USB Ad-Hoc distribution only; baseline IPA preserved_ |
| **SigilCraft** | `com.symonsays.sigilcraft` | `completed` | `1.0` | SigilCraftCoreTests: 4/4 passed (0.012s) | signed_verified | Verified | Freemium -> $6.99 One-Time Pro Unlock + optional Symon Cloud tokens · _macOS Xcode archive + StoreKit 2 Pro testing before public App Store_ |
| **SpecBench** | `com.symonsays.specbench` | `completed` | `1.0` | SpecBenchCoreTests: 4/4 passed (0.103s) | signed_verified | Verified | $9.99 One-Time Pro Unlock (zero ads, zero recurring subscription) · _macOS Xcode archive + StoreKit 2 Pro testing before public App Store_ |
| **PromptVault** | `com.symonsays.promptvault` | `completed` | `1.0` | Executed 6 tests, with 0 failures | signed_verified | Verified | $7.99 One-Time Pro Unlock + optional Symon 27B evaluation calls · _Autonomous 30-min App Factory build, test, IPA sign & SymonCloud push_ |
| **FocusLedger** | `com.symonsays.focusledger` | `completed` | `1.0` | Executed 4 tests, with 0 failures | signed_verified | Verified | $4.99 One-Time Purchase · _Queued after PromptVault_ |
| **LocalPulse** | `com.symonsays.localpulse` | `completed` | `1.0` | Executed 5 tests, with 0 failures | signed_verified | Verified | $6.99 One-Time Pro Unlock · _Queued after FocusLedger_ |
| **FieldSnap** | `com.symonsays.fieldsnap` | `packaging` | `1.0` | Executed 3 tests, with 0 failures | build_failed: xtool build failed rc=1 | Pending | $4.99 One-Time Purchase · _Queued after LocalPulse_ |
