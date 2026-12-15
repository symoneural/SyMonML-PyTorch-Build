# Symon Says LLC — Executive Dashboard & Portfolio Registry

**Governance:** **Garrett** (Engineering & Technical Architecture) · **Ben** (Business & Financial Review)  
**Shared Policies:** [`AGENTS.md`](../AGENTS.md) · [`RELEASE-NOTES.md`](../RELEASE-NOTES.md) · Skill: `~/.agents/skills/symoncloud-storage/SKILL.md`  
**Epistemic Legend:** `[Verified Fact]` observed directly on disk/live stack · `[Estimate]` scoped projection · `[Proposal]` pending Garrett/Ben approval.

---

## 1. Live Commercial Products

| Product | Status | Live Endpoints / Surface | Verified Stack & Revenue Basis |
| --- | --- | --- | --- |
| **SyMoNeuRaL Web & API (`Symon 27B`)** | `[Verified Fact]` **Live Commercial** | `https://symoneural.com/` · `/v1/chat/completions` · `/api/sigils/*` · `/api/ravencalc/compute` | FastAPI + Uvicorn + Flask/React (`symonstack.service` active); `Symon-27B-IQ4_XS.gguf` (`cpp`, RTX 5070 Ti 16 GB, `8192` ctx); Open MCP keyless gateway; `/suggest` inbox; **Stripe Managed Payments Live** (`$9` / 350k tok, `$24` / 1.2M tok, `$59` / 3.5M tok, `txcd_10105001`). Stripe settled live charge totals are read directly from Stripe Dashboard (`stripe-cli`/Stripe MCP billing ledger) — one verified live purchase reported by founder; exact settled Stripe dollar revenue not queried in this session. |

---

## 2. Portfolio & Commercial Opportunity Assessments

*(Assessments cover customer problem, addressable market, differentiation, revenue model, dev/ops cost, licensing, security/privacy, maintenance, and readiness.)*

| Asset / Product | Stage & Provenance | Problem / Market / Differentiation | Revenue Model & Est. Ops Cost | License & Security / Privacy | Maintenance & Readiness |
| --- | --- | --- | --- | --- | --- |
| **SyMoNeuRaL iOS** (`com.symonsays.symoneural`, v2.0 b1) | `[Verified Fact]` Signed Release IPA staged (`3.05 MB`, SymonCloud cataloged) | Mobile AI chat, Code, Sigils & `/suggest` for iOS customers without Safari friction. Differentiated by shared `SymonKit`, Reasoning tiers & Strict Local/Anonymous/Full MCP privacy modes. `[Estimate]` Targets prosumer iOS AI subscribers. | Consumes existing token packs (reuses live backend & Stripe web billing until native StoreKit/IAP review). `[Estimate]` Incremental iOS maintenance ~$0 infra; requires Apple Developer membership ($99/yr) for public release. | First-party proprietary Swift + `SymonKit`; privacy manifest (`PrivacyInfo.xcprivacy`); App API aliases verified. `[Proposal]` Avoid IAP fee disputes before Store release. | `[Verified Fact]` Side-loadable immediately on provisioned iPhone; **Beta/TestFlight ready pending Apple Dev Program** (~85% commercial). |
| **SymonControl iOS** (`com.symonsays.control`, v1.0 b1) | `[Verified Fact]` Signed candidate IPA (`3.85 MB`) + untouched baseline preserved | Mobile ops console for Garrett/Ben: Ops telemetry, Symon Chat, Training monitor, IDE bridge. Internal ops market. | Internal company ops tool ($0 external billing needed). Minimal incremental cost (uses owner bearer/admin APIs). | First-party proprietary Swift; strict admin RBAC; preserves `UserDefaults` (`symon_control_*`). No public distribution recommended. | `[Verified Fact]` Internal validation & upgrade ready (~90% internal readiness). |
| **RavenCalc iOS & API** (`com.symonsays.ravencalc`, v1.0 b1) | `[Verified Fact]` `/api/ravencalc/compute` live (200 OK) + Signed Release IPA (`1.07 MB`) | Symbolic math + derivation steps + physics/engineering solver backed by deterministic Python compute (low hallucinations). `[Estimate]` STEM students & engineers. | `[Proposal]` Freemium web/mobile tier or token-metered AI explanation add-on. Very low CPU compute cost per solve. | First-party proprietary Swift & Python (`symon_apps` router); zero PII required for solver. | `[Verified Fact]` Ready for device QA; `[Proposal]` Decide free utility lead-gen vs paid bundle (~75% ready). |
| **SymonTV (Android TV)** | `[Verified Fact]` Kotlin APK archived (`2.36 MB`, `SymonTV.apk` on SymonCloud); `streamer` Python backend | Living-room AI-assisted media/IPTV client (`portal/app/android/SymonTV`). `[Estimate]` Cord-cutter / niche media enthusiasts. | `[Proposal]` Companion app / subscription license. Low server cost if stream pass-through only. | Check third-party stream licensing compliance + Android TV signing keystore management before Play Store release. | `[Verified Fact]` APK staged; Android UI + backend QA pending (~50% ready). |
| **SymonSays (iOS skeleton)** | `[Verified Fact]` Incomplete hello-world scaffold | Superseded/early prototype inside `portal/app/apple/SymonSays`. | N/A until product identity vs `SyMoNeuRaL` is clarified. | Proprietary scaffold. | **Hold / Skip (10%)** — do not duplicate `SyMoNeuRaL`. |
| **SymoNeuralTVRestream (macOS)** | `[Verified Fact]` Broken macOS `.v13` Package (`HummingbirdFoundation` missing) | Legacy macOS HLS restreamer target. | Deferred unless macOS demand justifies Hummingbird 2.0 rewrite. | Proprietary scaffold. | **Skip / Deferred (20%)** — incompatible with iOS. |
| **SymonRemix / DJ** | `[Verified Fact]` Python FastAPI module gated OFF (`SYMON_REMIX_ENABLED=0`) | AI audio/DJ track mixing (`engine/app/remix`). | `[Proposal]` Niche creator tool only after clean rewrite. | `[Verified Fact]` **BLOCKER:** 7 files in `symoneural_dj/` carry `GPL-2.0-or-later` + Spotify Developer Terms conflict (`engine/app/remix/docs/LICENSING.md`). | **Blocked / On Hold** pending legal/rewrite decision. |
| **SymonOS & Symon Mining Control** (`firmware/symon-mining-os`, `engine/app/mining`, `symonML-miner` XC7010) | `[Verified Fact]` **Cross-Compiled + QEMU VM Verified + Portal UI Staged + 30-Min R&D Loop Active**; SymonCloud `restore-test` verified | Proprietary C11 thermal/fan watchdog (`symon-minerd-ctl`), Zynq XC7010 / AM335x / H616 DTBs & FIT `.itb`, headless QEMU VM boot, plus `CGMiner :4028` / `Whatsminer :4433` / `Braiins REST` / `Bitaxe AxeOS` fleet control (`docs/mining/`). `[Estimate]` Global ASIC operators @ `$0.0224/TH/day` hashprice seeking `~15%` undervolt efficiency gains. | `[Proposal]` `BRQ-05`: `$1.99/miner/mo` Control SaaS + `1.8%` Net-Gain-Guarded dev fee (`0 bps` hard-locked until customer consent & approval; waived if efficiency does not beat stock). Incremental host R&D cost ~$0; requires physical miner bench + Vivado env. | `[Verified Fact]` First-party `symon-minerd-ctl` & Python modules are proprietary (`SymonSayDistribute`); `meta-antminer` / `ESP-Miner` (`GPL-2.0`/`GPL-3.0`) strictly isolated (`LICENSING-AND-COMPLIANCE.md`). No unapproved signing bypasses. | **R&D Active (~55%)** — `symon-mining-rd.timer` live; **physical ASIC lab validation required before any field flash or fee activation**. |

---

## 3. Unified Project & Development Queue

1. **Completed This Cycle (`2026-12-12`):**
   - `[Verified Fact]` Deployed iOS client compatibility (`reasoning`, `open_mcp_enabled`, `privacy_mode` aliases + `strict_local`/`anonymous`/`full` normalization) to `engine/api/app.py` + `open_mcp_gateway.py` (8/8 Open MCP tests + billing/audit/switch/app tests pass).
   - `[Verified Fact]` Added `studio_mode` serialization in `SymonKit` (10/10 `SymonKitTests` pass); completed `RavenCalc` `@main`, `Info.plist`, & 1024px `ravencalcicon.png`.
   - `[Verified Fact]` Built & signed all 3 Release iOS IPAs into `/home/google/SymonBuilds/signed/` & synced + SHA-256 verified + `restore-test` verified to `symoncloud:SymonDev/`.
   - `[Verified Fact]` Created unified portfolio installer (`scripts/install_ios_portfolio.sh`) & SymonCloud storage/disk-guard utility (`scripts/symoncloud_storage.sh`) with automated tests (`tests/test_symoncloud_storage.py`).
2. **Active Next Queue:**
   - **Garrett USB Connect & Run:** Plug in & unlock iPhone `00008140-000145C02146801C`, run `bash /home/google/SymonStack/scripts/install_ios_portfolio.sh`, confirm all 3 apps launch & keep `SymonControl` saved settings.
   - **Customer Auth End-to-End QA from `SyMoNeuRaL` iOS:** Test registration/login, Chat, Code, Reasoning, Sigils, `/suggest`, and token balance against `https://symoneural.com`.
   - **SymonCloud Cold Archive Pass (Bounded):** Incrementally verify & migrate remaining non-secret archives from `/SymonCloud/KEEP/` and `/home/google/SymonBuilds/` using `scripts/symoncloud_storage.sh`.

---

## 4. Centralized Business Review Queue (Garrett & Ben)

| ID | Decision Needed | Owner | Impact & Recommendation |
| --- | --- | --- | --- |
| **BRQ-01** | Enable paid Apple Developer Program enrollment & choose App Store / TestFlight distribution path for `SyMoNeuRaL` + `RavenCalc` (ad-hoc/xtool limit expires `2027-12-12`). | Garrett & Ben | Enables public TestFlight & App Store distribution; `[Estimate]` $99/yr fee + Apple billing/IAP policy review vs web token packs. |
| **BRQ-02** | Decide fate of `SymonRemix / DJ`: cleanly rewrite without `GPL-2.0-or-later` files & Spotify API conflict OR archive permanently (`SYMON_REMIX_ENABLED=0`). | Garrett & Ben | Eliminates copyleft/TOS legal risk before any public launch. |
| **BRQ-03** | Approve scope & toolchain budget for **ASIC Mining Firmware** (`symonML-miner` / `symoneural-os`) — requires Vivado 2023.2 build environment + hardware test rig. | Garrett & Ben | Keeps Linux host focused on commercial inference while deciding if mining firmware is internal-only or commercial SDK. |
| **BRQ-04** | Review Antigravity App UI Permission & Automation toggles (one-time manual actions). | Garrett | Enable `App Factory Loop` and `Mining Firmware Development Loop` in Automations Dashboard if recurring unattended sweeps are desired; review `Auto` vs `Turbo` preset + explicit `Ask` rules in Settings UI. |
| **BRQ-05** | Commercialize **Symon Mining Control ($1.99/miner/mo SaaS)** and approve **1.8% Net-Gain-Guarded Developer Fee** (`docs/mining/DEVELOPER-FEE-PROPOSAL.md`) after physical ASIC testbench validation. | Garrett & Ben | Fee engine defaults to `0 bps` (`COMMERCIAL_FEE_ACTIVATED = False`) with mandatory customer consent, tax/accounting review, and automatic net-gain fee waiver (`symon J/TH < stock J/TH`). |

---

## 5. Resource Utilization, Operating Baseline & Risks

- **Hardware / Inference (`[Verified Fact]`):** NVIDIA RTX 5070 Ti (`16,303 MiB` VRAM total; `20 MiB` idle on standby, `36°C`); CUDA `llama-server` on standby serving `Symon 27B` `IQ4_XS`.
- **Storage Tiers (`[Verified Fact]`):**
  - `/` (`/dev/nvme0n1p2`): `104G` free / `192G` (`44%` used) — Linux OS & system runtime.
  - `/home` (`/dev/nvme0n1p3`): `252G` free / `768G` (`68%` used) — active code, `.venv`, local SQLite DBs & build caches (`25G` floor enforced by `cloud-guard`).
  - `/MinIO` (`/dev/sda1`): `663G` free / `670G` — MinIO object store + 6-hourly SQLite WAL offsite hot backups (`symon-backup.timer`).
  - `/SymonCloud` (`/dev/sda2`): `141G` free / `246G` — rclone VFS write-back cache (`150G` cap, `30G` min free) + staged `KEEP` archive.
  - **`symoncloud:` (`SymonDev/`)**: `29.277 TiB` free / `30 TiB` (`722.88 GiB` used, `3%`) — **Primary long-term engineering artifact platform** (`5` cataloged artifacts verified with SHA-256).
- **Primary Operational Risks:**
  1. Single-GPU sharing: running ad-hoc heavy local training or Vivado builds concurrently with customer chat degrades latency (`deploy-react-flask.sh` already enforces trainer cgroup checks; production inference always wins priority).
  2. Google Workspace Drive API quota: prior bulk moves hit `403 userRateLimitExceeded` (`2026-12-10`); bounded incremental `symoncloud_storage.sh push` with SHA-256 verification avoids hitting daily upload caps.
  3. Unchecked `/home` growth during multi-platform mobile/OS builds (mitigated automatically by `scripts/symoncloud_storage.sh guard` exit `75` pause threshold).
