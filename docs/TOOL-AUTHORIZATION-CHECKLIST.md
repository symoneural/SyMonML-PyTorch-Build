# SyMoNeuRaL Tool Authorization Checklist & Control Matrix

- **Generated (UTC):** 2026-12-12T22:06:16Z
- **Total Verified/Cataloged Capabilities:** 115
- **Boundary Rule:** Internal engineering MCPs (`platform/mcp/engineering-mcp-config.json`) remain **completely separate** from customer-facing Open MCP (`engine/api/hooks/open_mcp_gateway.py`).

## Summary Counts by Authorization Class

| Class | Meaning | Count | Installed/Active |
| :--- | :--- | ---: | ---: |
| **A** | Existing & Verified (Operational Now) | 44 | 44 |
| **B** | Safe Local / Public Read-Only Capabilities | 32 | 7 |
| **C** | Staged & Awaiting Account / OAuth Authorization | 14 | 1 |
| **D** | Privileged or Production-Sensitive (Mandatory Approval) | 12 | 7 |
| **E** | Optional, Expensive, or Host-Incompatible | 13 | 0 |

## One-Time Founder Action Queue (Exact Steps Needed From Garrett / Ben)

1. **Postman Plugin Sign-In (`installed_needs_auth`):** In Antigravity **Plugins Manager** (or prompt card), sign in to **Postman** (`postman_postman`) so API contract & mock tools activate.
2. **GitHub Org PAT Check (`github-mcp`):** Review GitHub organization conditional-access policy on `symoneural` if you want GitHub MCP searches over `symoneural/SyMonML-PyTorch-Build` via PAT (local git SSH already pushes cleanly).
3. **Staged Partner Plugins Requiring OAuth / Paid Seats (Install & Authorize ONLY What We Adopt):**
   - **Design:** Figma (`antigravity-plugins-partners/plugin/figma` · `https://mcp.figma.com/mcp`)
   - **Issue Tracking / PM:** Linear (`antigravity-plugins-partners/plugin/linear` · `https://mcp.linear.app/mcp`) and/or Notion (`antigravity-plugins-partners/plugin/notion`)
   - **Error / Ops Monitoring:** Sentry (`antigravity-plugins-partners/plugin/sentry`) and/or Grafana Cloud (`antigravity-plugins-partners/plugin/grafana-cloud-mcp`)
   - **Edge / Managed DB (Optional):** Cloudflare (`antigravity-plugins-partners/plugin/cloudflare`) and/or Supabase (`antigravity-plugins-partners/plugin/supabase`)
4. **Store Accounts & Hardware (Deferred to `BRQ-01` / `BRQ-03`):**
   - Paid Apple Developer Program ($99/yr) + macOS/Xcode Archive Runner (for TestFlight & App Store Connect).
   - Google Play Developer Registration ($25 one-time) + Play Console Service Account JSON (for closed/prod tracks).
   - Vivado 2023.2 build environment (only if advancing XC7010 ASIC firmware beyond archived scripts).

## Class A — Existing & Verified (Operational Now)

| ID | Name | Division | Kind | Status | Version / Pin | License | Auth / Approval Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `bitsandbytes_accelerate` | BitsAndBytes + Accelerate | `ai_and_model_adaptation` | `library` | `installed_verified` | `bitsandbytes 0.51.0 / accelerate 1.16.0` | MIT (`bitsandbytes`) / Apache-2.0 (`acce | None |
| `hf_datasets` | HF Datasets | `ai_and_model_adaptation` | `library` | `installed_verified` | `datasets 5.2.0` | Apache-2.0 | None (HF_TOKEN for gated datasets) |
| `llama_cpp` | llama.cpp (sm_120a CUDA + stdio) | `ai_and_model_adaptation` | `cli` | `installed_verified` | `llama.cpp native sm_120a (b12909-lineage / built` | MIT | None local |
| `nvidia_cuda_toolkit` | NVIDIA CUDA Toolkit + Nsight (nvcc/ncu/nsys) | `ai_and_model_adaptation` | `cli` | `installed_verified` | `13.4` | NVIDIA CUDA EULA (Proprietary runtime) | None local |
| `peft_qlora` | PEFT (LoRA / QLoRA Adapters) | `ai_and_model_adaptation` | `library` | `installed_verified` | `peft 0.22.0` | Apache-2.0 | None |
| `pytorch` | PyTorch + CUDA 13.4 Runtime | `ai_and_model_adaptation` | `library` | `installed_verified` | `torch 2.15.0` | BSD-3-Clause | None local |
| `transformers` | Hugging Face Transformers | `ai_and_model_adaptation` | `library` | `installed_verified` | `transformers 5.27.0` | Apache-2.0 | None (HF_TOKEN only for gated) |
| `adb_cli` | Android Debug Bridge (`adb`) | `android` | `cli` | `installed_verified` | `Android Debug Bridge version 1.0.41` | Apache-2.0 | USB debugging RSA authorization (`~/.android/adbkey`) |
| `android_cli_sdk` | Android CLI Plugin + Android SDK (API 35/36) | `android` | `plugin` | `installed_verified` | `1.1.17123800 (build-tools 35.0.1/36.0.0; platfor` | Apache-2.0 / Android SDK License | None for local SDK; Android Dev licenses accepted |
| `gradle_build` | Gradle Wrapper (`./gradlew`) | `android` | `cli` | `installed_verified` | `SymonTV gradlew + openjdk version "21.0.13" 2026` | Apache-2.0 | Release keystore ONLY for signed Play uploads (keep outside Git) |
| `kotlin` | Kotlin + Jetpack Compose | `android` | `sdk` | `repo_integrated` | `Compose BOM via SymonTV Gradle + JDK 21` | Apache-2.0 | None local |
| `symon_tv_android` | SymonTV Android TV Codebase | `android` | `sdk` | `repo_integrated` | `v1.0.0 (SymonBuilds/SymonTV.apk 2.36 MB verified` | SymonSaysLLC Proprietary License 1.0 | Debug keystore local; upload keystore required for Play |
| `libimobiledevice` | libimobiledevice (idevice_id / ideviceinfo / ideviceinstaller) | `apple` | `cli` | `installed_verified` | `ideviceinstaller ideviceinstaller 1.1.1` | LGPL-2.1 (CLI tools only; external proce | Physical iPhone Trust + `/var/lib/lockdown/*.plist` (protected) |
| `swift_toolchain` | Swift 6.4 Toolchain + Linux Darwin Cross SDK | `apple` | `cli` | `installed_verified` | `Swift version 6.4 (swift-6.4-RELEASE)` | Apache-2.0 | None local |
| `swiftpm` | Swift Package Manager (SwiftPM) | `apple` | `cli` | `installed_verified` | `bundled w/ Swift version 6.4 (swift-6.4-RELEASE)` | Apache-2.0 | None local |
| `swiftui_apple` | SwiftUI Framework | `apple` | `sdk` | `installed_verified` | `iOS 17+ SDK (via Darwin artifactbundle)` | Apple SDK SLA | None |
| `xctest_testing` | XCTest / Swift Testing Framework | `apple` | `sdk` | `installed_verified` | `Swift 6.4 Testing + XCTest (10/10 pass)` | Apache-2.0 / Apple SLA | None local |
| `xtool_cli` | xtool Cross-Platform iOS Builder & Signer | `apple` | `cli` | `installed_verified` | `xtool 1.20.1` | MIT | ASC Key ID `L285RPSHM5` (`~/.config/xtool/AuthKey_*.p8`) |
| `fastapi` | FastAPI + Uvicorn + Pydantic | `backend` | `sdk` | `installed_verified` | `fastapi 0.165.2 / uvicorn 0.56.0 / pydantic 2.14` | MIT | None |
| `fastmcp_mcp` | Model Context Protocol Python SDK / FastMCP | `backend` | `sdk` | `repo_integrated` | `not_installed` | MIT | Per implemented server |
| `flask` | Flask Edge Portal & Static Host | `backend` | `library` | `installed_verified` | `flask 3.1.3` | BSD-3-Clause | None |
| `rust_clippy_audit` | Rust Cargo Toolchain (`rustc` / `cargo` / `cargo-audit`) | `backend` | `cli` | `installed_verified` | `rustc 1.98.1 (48a229cea 2026-09-01) · cargo 1.98` | MIT / Apache-2.0 | None local |
| `symon_multi_sdks` | SymonStack Multi-Runtime SDKs (Rust/Python/TS/Swift) | `backend` | `sdk` | `repo_integrated` | `Rust rustc 1.98.1 (48a229cea 2026-09-01) · Node ` | SymonSaysLLC Proprietary License 1.0 | Owner/Customer bearer token for HTTP; OS user socket permissions  |
| `uv_pkg_mgr` | Astral `uv` Python Package & Tool Manager | `backend` | `cli` | `installed_verified` | `uv 0.12.15 (x86_64-unknown-linux-gnu)` | MIT / Apache-2.0 | None local |
| `antigravity_orchestration` | Antigravity CLI + SDK + Claude Code + Codex Harnesses | `commercial_operations` | `hybrid` | `installed_verified` | `agy=1.5.29 · claude=2.1.340 (Claude Code) · code` | Proprietary Vendor Tools | Configured OAuth sessions |
| `opentelemetry` | OpenTelemetry SDK (Python / Multi-Lang) | `commercial_operations` | `sdk` | `installed_verified` | `opentelemetry-api 1.46.1` | Apache-2.0 | None local |
| `symon_open_mcp_gw` | SymonStack Customer Open MCP Gateway (`22` Servers) | `commercial_operations` | `mcp_server` | `repo_integrated` | `22/22 verified (`open_mcp_gateway.py`)` | SymonSaysLLC Proprietary + Apache-2.0/MI | Keyless public endpoints (strictly isolated from internal enginee |
| `podman` | Podman Rootless Containers | `data_and_infrastructure` | `cli` | `installed_verified` | `podman version 5.4.2` | Apache-2.0 | None rootless |
| `sqlite_wal` | SQLite 3 WAL + Hot Backup Engine | `data_and_infrastructure` | `cli` | `installed_verified` | `cli 3.46.1 2024-08-13 09:16:08 c9c2ab54ba1f5f463` | Public Domain | Filesystem 0600 ownership |
| `katex_markdown` | KaTeX Mathematical Typesetting | `frontend` | `library` | `installed_verified` | `^0.19.1` | MIT | None |
| `playwright` | Playwright Browser Automation & MCP | `frontend` | `mcp_server` | `repo_integrated` | `pip=not_installed · OpenMCP stdio playwright_mcp` | Apache-2.0 | None local |
| `react` | React 19 | `frontend` | `library` | `installed_verified` | `^19.0.0` | MIT | None |
| `vite` | Vite Build System | `frontend` | `cli` | `installed_verified` | `pkg=^6.2.0 cli=vite/6.4.6 linux-x64 node-v24.19.` | MIT | None |
| `cmake_ninja` | CMake & Ninja Native Build System | `linux` | `cli` | `installed_verified` | `cmake version 3.31.6 · ninja 1.13.0.git.kitware.` | BSD-3-Clause (`cmake`) / Apache-2.0 (`ni | None |
| `dpkg_apt` | Debian `dpkg-deb` & Signed APT Repo Tooling | `linux` | `cli` | `installed_verified` | `Debian 'dpkg-deb' package archive backend versio` | GPL-2.0+ (packager tool) | GPG package signing key (strictly offline/isolated) |
| `media_ffmpeg_imagemagick` | FFmpeg 7.1 & ImageMagick 7 | `linux` | `cli` | `installed_verified` | `ffmpeg 7.1.5-0+deb13u1 · ImageMagick 7.1.1-43` | LGPL/GPL CLI binaries (never statically  | None |
| `qemu_virtualization` | QEMU / KVM + U-Boot + OVMF Test Harness | `linux` | `cli` | `installed_verified` | `QEMU emulator version 10.0.13 (Debian 1:10.0.13+` | GPL-2.0 (hypervisor CLI only) | User `kvm` group (already active) |
| `context7_mcp` | Context7 Documentation MCP | `repository_engineering` | `mcp_server` | `repo_integrated` | `Hosted MCP + Marketplace: context7` | MIT (Upstash) | None for anonymous tier (API key raises rate limits) |
| `deepwiki_mcp` | DeepWiki GitHub Intelligence MCP | `repository_engineering` | `mcp_server` | `repo_integrated` | `Hosted remote MCP` | Public Read-Only Terms | None (keyless public repos only) |
| `gdrive_plugin` | Google Drive & rclone SymonCloud | `repository_engineering` | `hybrid` | `installed_verified` | `gdrive plugin + rclone rclone v1.75.1` | Apache-2.0 (`rclone`); Google Workspace  | Google OAuth (gpmcdonald87@gmail.com connected in gdrive plugin & |
| `git_cli` | Git | `repository_engineering` | `cli` | `installed_verified` | `git version 2.47.3` | GPL-2.0-only (build/VCS tool only; never | SSH deploy/user key (~/.ssh) for remote push |
| `github_mcp` | GitHub (Antigravity MCP + SSH) | `repository_engineering` | `mcp_server` | `installed_verified` | `installed_plugin + git ssh (gh version 2.46.0 (2` | MIT (server); GitHub ToS | GitHub PAT (GITHUB_PAT staged in plugin; org conditional-access g |
| `placement_copyleft_gate` | SymonSays Placement Triage & Copyleft Tracer | `security` | `skill` | `installed_verified` | `local skills active` | SymonSaysLLC Proprietary License 1.0 | None local |
| `z3_prover` | Microsoft Z3 SMT Theorem Prover | `security` | `cli` | `installed_verified` | `installed at ~/.local/bin/z3` | MIT | None local |

## Class B — Safe Local / Public Read-Only Capabilities

| ID | Name | Division | Kind | Status | Version / Pin | License | Auth / Approval Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `gemini_api_plugin` | Google Gemini API Plugin & Docs MCP | `ai_and_model_adaptation` | `plugin` | `installed_verified` | `installed plugin v2.10.1` | Apache-2.0 SDK / Google API ToS (metered | GEMINI_API_KEY for metered API calls; docs MCP keyless |
| `huggingface_hub` | Hugging Face Hub & MCP | `ai_and_model_adaptation` | `hybrid` | `repo_integrated` | `huggingface-hub not_installed + MCP` | Apache-2.0 (`huggingface_hub`) | Keyless public downloads; HF_TOKEN for gated weights/uploads |
| `trl` | HF TRL (SFT / DPO / GRPO) | `ai_and_model_adaptation` | `library` | `not_installed_available` | `not_installed` | Apache-2.0 | None |
| `android_emulator` | Android Emulator / AVD (KVM) | `android` | `cli` | `not_installed_available` | `SDK package not yet installed (group `kvm` activ` | Apache-2.0 / Proprietary Google APIs ima | None |
| `espresso_compose_test` | Espresso & Compose UI Testing | `android` | `sdk` | `repo_integrated` | `AndroidX Test (ready per project Gradle)` | Apache-2.0 | None |
| `grpc` | gRPC (Python grpcio + Protobuf) | `backend` | `sdk` | `installed_verified` | `grpcio 1.86.0` | Apache-2.0 | TLS/mTLS or UDS permissions |
| `openapi_generator` | OpenAPI Generator | `backend` | `cli` | `not_installed_available` | `upstream @openapitools/openapi-generator-cli (Ja` | Apache-2.0 | None |
| `redocly_cli` | Redocly CLI (OpenAPI Lint & Docs) | `backend` | `cli` | `not_installed_available` | `npm @redocly/cli (not installed)` | MIT | None (OSS lint features offline) |
| `schemathesis` | Schemathesis Property-Based API Fuzzing | `backend` | `cli` | `not_installed_available` | `not_installed` | MIT | Test API token only (staging URLs) |
| `symon_studio_ref` | Symon Studio (Windows CUDA Desktop Reference) | `backend` | `sdk` | `repo_integrated` | `main @ e3f12e8` | SymonSaysLLC Proprietary + component att | GitHub repo access (already inspected via PAT) |
| `k6_load` | Grafana k6 HTTP/SSE Load Testing | `commercial_operations` | `cli` | `not_installed_available` | `not_installed` | AGPL-3.0 (standalone load CLI ONLY) | Staging bearer token only |
| `locust_load` | Locust Python Distributed Load Testing | `commercial_operations` | `cli` | `not_installed_available` | `not_installed` | MIT | Test account creds |
| `prometheus_metrics` | Prometheus Metrics Endpoint & Scraper | `commercial_operations` | `cli` | `not_installed_available` | `upstream container + python `prometheus-client`` | Apache-2.0 | Loopback-only metrics endpoint |
| `duckdb` | DuckDB Analytical Engine | `data_and_infrastructure` | `library` | `not_installed_available` | `not_installed` | MIT | None local |
| `qdrant` | Qdrant Vector Database | `data_and_infrastructure` | `hybrid` | `not_installed_available` | `not_installed` | Apache-2.0 | Optional QDRANT_API_KEY |
| `redis` | Redis / Valkey Key-Value Cache & Queue | `data_and_infrastructure` | `cli` | `not_installed_available` | `not_installed` | BSD-3-Clause (`Valkey`) / Redis dual lic | AUTH password / ACL when enabled |
| `axe_core` | axe-core Accessibility Engine | `frontend` | `library` | `not_installed_available` | `upstream @axe-core/playwright (not installed)` | MPL-2.0 (weak file-level copyleft; dev/Q | None |
| `chrome_devtools_plugin` | Chrome DevTools MCP Plugin | `frontend` | `plugin` | `not_installed_available` | `Marketplace: chrome-devtools-plugin + builtin br` | Apache-2.0 | None local |
| `lighthouse` | Google Lighthouse Performance/PWA Auditor | `frontend` | `cli` | `not_installed_available` | `npm lighthouse CLI (not installed)` | Apache-2.0 | None |
| `storybook` | Storybook UI Component Workshop | `frontend` | `cli` | `not_installed_available` | `upstream v8.x (not installed)` | MIT | None |
| `tailwindcss` | Tailwind CSS | `frontend` | `library` | `not_installed_available` | `upstream v4.x (SymonStack uses custom CSS variab` | MIT | None |
| `debian_live_build` | Debian `live-build` | `linux` | `cli` | `not_installed_available` | `not_installed` | GPL-3.0+ (build tool ONLY; does not tain | Root/fakeroot inside Podman privileged/isolated container ONLY |
| `debootstrap` | Debian `debootstrap` | `linux` | `cli` | `not_installed_available` | `not_installed` | MIT | Containerized chroot capability |
| `iso_squashfs_tools` | squashfs-tools & xorriso ISO Mastering | `linux` | `cli` | `installed_verified` | `squashfs 1:4.6.1-1 · xorriso 1.5.6-1.2+b1` | GPL-2.0 / GPL-3.0 (image tools only) | None |
| `yocto_bitbake_oe` | Yocto Project / BitBake / OpenEmbedded (Scarthgap) | `linux` | `hybrid` | `repo_integrated` | `Archived Scarthgap in /SymonCloud/KEEP/symoneura` | MIT / GPL-2.0-only (build tool/recipes — | None (isolated build container/work dir) |
| `gitleaks` | Gitleaks Secret & Credential Scanner | `security` | `cli` | `not_installed_available` | `not_installed` | MIT | None |
| `grype` | Anchore Grype Vulnerability Matcher | `security` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 | None |
| `openssf_scorecard` | OpenSSF Scorecard | `security` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 | Read-only GitHub token |
| `owasp_zap` | OWASP ZAP Dynamic Web App Security Scanner | `security` | `cli` | `not_installed_available` | `upstream container `ghcr.io/zaproxy/zaproxy` (ru` | Apache-2.0 | None |
| `semgrep` | Semgrep SAST Scanner | `security` | `cli` | `not_installed_available` | `not_installed` | LGPL-2.1 (CLI tool only) | None for OSS local CE rules |
| `syft_sbom` | Anchore Syft SBOM Generator | `security` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 | None |
| `trivy` | Aqua Trivy Vulnerability & Misconfig Scanner | `security` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 | None (fetches public vuln DB) |

## Class C — Staged & Awaiting Account / OAuth Authorization

| ID | Name | Division | Kind | Status | Version / Pin | License | Auth / Approval Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `mlflow` | MLflow Experiment Tracking | `ai_and_model_adaptation` | `library` | `not_installed_available` | `not_installed` | Apache-2.0 | Optional tracking server URI |
| `firebase_suite` | Firebase Crashlytics / App Distribution | `android` | `sdk` | `not_installed_available` | `SDK / CLI (not installed)` | Google Cloud/Firebase Terms | Google/Firebase OAuth + `google-services.json` |
| `postman_plugin` | Postman API Platform Plugin | `backend` | `plugin` | `installed_needs_auth` | `installed plugin v0.2.0 (waiting sign-in)` | Postman Terms | Postman account sign-in (`postman_postman` waiting on sign-in per |
| `cloudflare_plugin` | Cloudflare Workers / DNS / R2 Plugin + Open MCP | `commercial_operations` | `plugin` | `not_installed_available` | `docs MCP active · Marketplace: cloudflare` | Apache-2.0 SDK / Cloudflare Terms | None for Docs MCP; `CLOUDFLARE_API_TOKEN` for account/DNS/Workers |
| `grafana_mcp` | Grafana & Grafana Cloud MCP Plugin | `commercial_operations` | `plugin` | `not_installed_available` | `Marketplace: grafana-cloud-mcp (or local OSS Pod` | AGPL-3.0 (Grafana OSS container) / Cloud | Grafana Service Account Token / Cloud OAuth |
| `sentry_plugin` | Sentry Error & Release Monitoring Plugin | `commercial_operations` | `plugin` | `not_installed_available` | `Marketplace: sentry` | FSL-1.1-Apache-2.0 (Self-host) / Sentry  | Sentry OAuth / SENTRY_AUTH_TOKEN |
| `tinyfish_qa` | TinyFish Independent Web QA Agent | `commercial_operations` | `external_service` | `not_configured_staged` | `External SaaS audit service (prior run 43337671 ` | Commercial QA Service Terms | External TinyFish run submission / public URLs only |
| `supabase_plugin` | Supabase (Antigravity Plugin) | `data_and_infrastructure` | `plugin` | `not_installed_available` | `Marketplace: supabase (not installed)` | Apache-2.0 (self-host) / SaaS Terms | Supabase OAuth / Access Token (SUPABASE_ACCESS_TOKEN) |
| `figma_mcp` | Figma (Antigravity Plugin + Official MCP) | `frontend` | `mcp_server` | `not_installed_available` | `com.figma.mcp/mcp 1.0.3 (Marketplace: figma)` | Figma Terms (commercial SaaS) | Figma OAuth / Personal Access Token (FIGMA_ACCESS_TOKEN) |
| `gh_cli` | GitHub CLI (gh) | `repository_engineering` | `cli` | `installed_verified` | `gh version 2.46.0 (2025-01-13 Debian 2.46.0-3)` | MIT | gh auth login / GH_TOKEN |
| `linear_mcp` | Linear (Antigravity Plugin + Official MCP) | `repository_engineering` | `mcp_server` | `not_installed_available` | `app.linear/linear 1.0.2 (Marketplace: linear)` | Linear Terms (commercial SaaS) | Linear OAuth / API Key (LINEAR_API_KEY) |
| `notion_mcp` | Notion (Antigravity Plugin) | `repository_engineering` | `plugin` | `not_installed_available` | `Marketplace: notion (official partner)` | Notion Terms (commercial SaaS) | Notion OAuth integration token |
| `codeql` | GitHub CodeQL SAST Engine | `security` | `cli` | `not_installed_available` | `not_installed` | GitHub CodeQL Terms | GitHub CodeQL license (free public repos; GHAS for private) |
| `renovate` | Mend Renovate Automated Dependency Updates | `security` | `ci_platform` | `not_configured_staged` | `GitHub App / OSS CLI` | AGPL-3.0 (self-host) / GitHub App free t | GitHub repo PR write permission |

## Class D — Privileged or Production-Sensitive (Mandatory Approval)

| ID | Name | Division | Kind | Status | Version / Pin | License | Auth / Approval Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `google_play_api` | Google Play Developer API | `android` | `sdk` | `not_configured_staged` | `v3 REST API` | Google API Terms | Google Cloud Service Account JSON (`GOOGLE_PLAY_SERVICE_ACCOUNT_J |
| `app_store_connect_api` | App Store Connect API (REST / JWT) | `apple` | `sdk` | `installed_needs_auth` | `v3 REST (Key L285RPSHM5 present locally)` | Apple Developer Program License | ASC `.p8` Private Key (strictly credential-isolated in ~/.config/ |
| `storekit` | Apple StoreKit 2 In-App Purchases | `apple` | `sdk` | `not_installed_available` | `iOS SDK framework` | Apple SDK SLA | App Store Connect Paid Applications agreement + StoreKit configur |
| `caddy_tls` | Caddy 2 Automatic TLS & Reverse Proxy | `commercial_operations` | `cli` | `installed_verified` | `v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2` | Apache-2.0 | Root `/etc/caddy/Caddyfile` (`PRODUCTION EXCLUSION` — manual appr |
| `stripe_billing_plugin` | Stripe Managed Payments, CLI & Antigravity Plugin | `commercial_operations` | `plugin` | `installed_verified` | `stripe cli stripe version 1.56.3 + plugin v0.0.2` | Proprietary SaaS + Stripe Services Agree | ~/.config/symon/stripe.env.live (protected prod) vs Stripe MCP OA |
| `minio_s3` | MinIO Self-Hosted S3 Object Store | `data_and_infrastructure` | `hybrid` | `installed_verified` | `mc version DEVELOPMENT.GOGET (commit-id=DEVELOPM` | AGPL-3.0 (standalone HTTP process ONLY — | ~/.config/minio/env + `~/.mc/config.json` (protected) |
| `postgresql` | PostgreSQL 17 | `data_and_infrastructure` | `cli` | `installed_verified` | `psql (PostgreSQL) 17.12 (Debian 17.12-0+deb13u1)` | PostgreSQL License (permissive) | DB role credentials (never share prod SQLite/PG creds) |
| `symon_host_backup` | SQLite WAL Off-NVMe Hot Backup Timer | `data_and_infrastructure` | `cli` | `installed_verified` | `systemd user timer active` | SymonSaysLLC Proprietary License 1.0 | Local user backup privileges (`0700` dir) |
| `linux_kernel_tools` | Linux Kernel / Firmware / FPGA R&D (`symonML-miner`) | `linux` | `hybrid` | `installed_verified` | `sbsign sbsign 0.9.4 · mokutil 0.7.2` | GPL-2.0 (`Linux kernel` — strictly isola | MOK/Secure Boot keys offline only (Vivado 2023.2 missing on host) |
| `systemd_tooling` | systemd Service, Isolation & Timer Architecture | `linux` | `cli` | `installed_verified` | `systemd 257 (257.13-1~deb13u1)` | LGPL-2.1+ | User `systemctl --user` vs root `systemctl` (approval required fo |
| `github_actions` | GitHub Actions | `repository_engineering` | `ci_platform` | `not_configured_staged` | `GitHub SaaS v2` | GitHub ToS | GitHub repository write + workflow scope |
| `cosign` | Sigstore `cosign` Artifact Signing & Attestation | `security` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 | Hardware/offline KMS key or OIDC Fulcio |

## Class E — Optional, Expensive, or Host-Incompatible

| ID | Name | Division | Kind | Status | Version / Pin | License | Auth / Approval Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `vllm` | vLLM Inference Engine | `ai_and_model_adaptation` | `sdk` | `not_installed_available` | `not_installed` | Apache-2.0 | None |
| `jetpack_benchmark` | Jetpack Macrobenchmark | `android` | `sdk` | `not_installed_available` | `androidx.benchmark upstream` | Apache-2.0 | None |
| `fastlane` | Fastlane iOS/Android Release Automation | `apple` | `cli` | `not_installed_available` | `not installed (requires Ruby + macOS for `gym`/T` | MIT | ASC API key / Google Play JSON |
| `xcode` | Apple Xcode & xcrun/xcodebuild | `apple` | `cli` | `incompatible_linux_host` | `requires macOS host (not available natively on D` | Apple Xcode License | Apple ID + macOS runner |
| `graphql_strawberry` | GraphQL (Strawberry GraphQL) | `backend` | `library` | `not_installed_available` | `not_installed` | MIT | None (inherits FastAPI auth) |
| `docker_compat` | Docker CLI / Compose Compatibility | `data_and_infrastructure` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 (CLI) | None |
| `kubernetes_helm` | Kubernetes (`kubectl` / `k3s` / Helm) | `data_and_infrastructure` | `cli` | `not_installed_available` | `not_installed` | Apache-2.0 | Kubeconfig cluster context |
| `puppeteer` | Puppeteer Headless Chrome SDK | `frontend` | `sdk` | `not_installed_available` | `npm upstream (optional; Playwright preferred)` | Apache-2.0 | None |
| `buildroot` | Buildroot Embedded Linux Generator | `linux` | `cli` | `not_installed_available` | `upstream LTS 2025.02+ (not installed)` | GPL-2.0 (builder tool only) | None local |
| `gitlab_ci` | GitLab CI | `repository_engineering` | `ci_platform` | `not_installed_available` | `GitLab Runner upstream` | MIT (runner) | GitLab Runner registration token |
| `gitlab_mcp` | GitLab (glab + Official MCP) | `repository_engineering` | `mcp_server` | `not_installed_available` | `upstream com.gitlab/mcp v0.0.1 (glab not install` | MIT (GitLab CE) / GitLab ToS | GitLab OAuth / Personal Access Token (GITLAB_TOKEN) |
| `jira_atlassian_cli` | Jira / Atlassian Teamwork Graph CLI | `repository_engineering` | `plugin` | `not_installed_available` | `Marketplace: atlassian-twg-cli` | Atlassian Cloud Terms | Atlassian Cloud OAuth / API token |
| `sonarqube_cortex_plugins` | SonarQube & Cortex AppSec Antigravity Plugins | `security` | `plugin` | `not_installed_available` | `Marketplace: sonarqube / cortex-appsec` | LGPL (`SonarQube CE`) / Commercial SaaS | SonarQube / Cortex tenant token + subscription |
