# SymonStack Engineering Platform Master Roadmap

Consolidates ecosystem reconciliation, 115 verified/staged engineering capabilities, authorization boundaries, 23 custom agents, 20 lifecycle skills, the Symon Application Factory, AI Model adaptation (`Symon 27B` + future `Qwen4-35B` eval), Symon Linux distribution, and mobile store workflows.

---

## 1. Reconciled Symon Says LLC Ecosystem Registry

| Asset / Product | Authoritative Location / Repo | Live / Ready State | Reusable Core Role |
| :--- | :--- | :--- | :--- |
| **SyMoNeuRaL Commercial Web & API** | `/home/google/SymonStack` (`main` @ `github.com/symoneural/SyMonML-PyTorch-Build`, `https://symoneural.com/`) | **LIVE COMMERCIAL** (`symonstack.service`, Caddy TLS, Stripe Managed Payments) | Shared FastAPI core, session/token auth, atomic billing ledger, Open MCP gateway, React 19 + KaTeX UI. |
| **Symon 27B Production Model** | `training/symon-27b/` + `engine/cpp/build/bin/{symon-stdio,llama-server}` | **PRODUCTION BASELINE** (`49.52 tok/s`, `0.153s` TTFT, `12/12` Arena, `14,846 MiB` VRAM) | Default reasoning/chat/code/Sigils intelligence over hybrid UDS/stdio. |
| **Symon Studio (Windows CUDA)** | `github.com/SyMoNSaYsLLC/symon-studio` (`main` @ `e3f12e8`) | **REFERENCE / WINDOWS** (Python 3.14, CUDA 13.5 `b12909`, `llama.cpp`, PowerShell) | Primary blueprint for Windows desktop archetype, model cards, and local GGUF verification. |
| **SymonControl (iOS)** | `.worktrees/dev-apps/portal/app/apple/SymonControl` | **CANDIDATE SIGNED** (`3.85 MB` IPA; baseline `SymonControl.ipa` preserved) | Internal owner/admin mobile operations, Ops telemetry, Training monitor, IDE bridge. |
| **SyMoNeuRaL / SymonChat (iOS)** | `.worktrees/dev-apps/portal/app/apple/Symoneural` | **SIGNED READY** (`3.05 MB` IPA `v2.0 b1`; `studio_mode` & API aliases verified) | Mobile customer app built cleanly atop shared `SymonKit` + `SymonInference`. |
| **RavenCalc** | `engine/app/ravencalc/` + `.worktrees/dev-apps/portal/app/apple/RavenCalc` | **LIVE API + SIGNED iOS IPA** (`1.07 MB`, `/api/ravencalc/compute` 200 OK) | Shared SymPy symbolic math engine + reusable SwiftUI app package. |
| **Sigils & Visual Engines** | `engine/app/sigils/` + `training/symon-{sticker,upscale,generate,restyle,restore,repair}` | **LIVE CUTOUT/SVG** (`25` tok CPU cutout + `SSD-1B` GPU image gen) | Vector Sigils, transparent PNG extraction, image restyle/upscale models. |
| **SymonTV / Streamer / Voice / Live** | `engine/app/{streamer,voice,live}` + `portal/app/android/SymonTV` | **PARTIAL / ANDROID APK READY** (`2.36 MB` `SymonTV.apk`) | Existing Android Jetpack Compose base (`v1.0.0`, API 28–36) + backend media APIs. |
| **SymonRemix / DJ** | `engine/app/remix/` | **HELD OFF (`SYMON_REMIX_ENABLED=0`)** | 7 files in `symoneural_dj/` declare `GPL-2.0-or-later` + Spotify Terms conflict; quarantined until `BRQ-02` resolution. |
| **SymonOS & Mining Firmware** | `/SymonCloud/KEEP/symoneural-os-main` (Scarthgap) + `/SymonCloud/KEEP/apps_archive_src/symonML-miner` (`XC7010`) | **R&D ARCHIVED** | Seed layers for Path C Yocto appliances; Vivado 2023.2 missing on host (`BRQ-03`). |
| **SymonCloud 30 TB & MinIO** | `symoncloud:SymonDev/` (`29.277 TiB` free) + `/MinIO/` (`663G` free) + `scripts/symoncloud_storage.sh` | **ACTIVE VERIFIED** | Long-term artifact preservation (`6` cataloged artifacts SHA-256 verified + `restore-test`). |
| **21 Org Historical/Support Repos** | `github.com/SyMoNSaYsLLC/*` (`SymonSaySource`, `SymonSayDistribute`, `SymonSayOSS`, `SymonSayOpen`, `api-endpoint-mapper`, `kalshi-bridge`, etc.) | **INVENTORIED** | Provenance pins, copyleft isolation repos (`SymonSayOSS`/`Open`), and connector blueprints. |

---

## 2. Deliverable Document Index (All Platform Components)

| Deliverable | Purpose & Scope |
| :--- | :--- |
| [CAPABILITY-REGISTRY.json](CAPABILITY-REGISTRY.json) | Machine-readable inventory of **115 verified/staged tools, MCPs, SDKs, CLIs, plugins & skills** across 10 engineering divisions (`platform/registry/build_platform_catalog.py`). |
| [TOOL-AUTHORIZATION-CHECKLIST.md](TOOL-AUTHORIZATION-CHECKLIST.md) | Class **A–E** control matrix, internal vs customer Open MCP isolation (`platform/mcp/`), and exact founder sign-in/approval checklist. |
| [SECURITY-AND-PERMISSIONS.md](SECURITY-AND-PERMISSIONS.md) | Zone 0–3 security boundaries, least privilege, secret/PII hygiene, prompt-injection defense, and dependency pinning rules. |
| [AGENT-REGISTRY.md](AGENT-REGISTRY.md) | **23 scoped Antigravity custom subagent definitions** in [`platform/agents/`](../platform/agents/) (valid tool lists, isolated worktree rules). |
| [SKILL-REGISTRY.md](SKILL-REGISTRY.md) | **20 lifecycle skills** in [`platform/skills/`](../platform/skills/) wired via `.agents/skills.json` + `~/.gemini/config/skills/`. |
| [APPLICATION-FACTORY-ARCHITECTURE.md](APPLICATION-FACTORY-ARCHITECTURE.md) | 12-stage factory pipeline, 12 target archetypes (`platform/factory/archetypes.json`), shared core components, and real pilot benchmarks. |
| [MODEL-ENGINEERING-ROADMAP.md](MODEL-ENGINEERING-ROADMAP.md) | 15-stage AI lifecycle, `Symon 27B` baseline lock, `Qwen4-35B` VRAM/throughput evaluation gate, and GPU scheduling discipline. |
| [LINUX-DISTRIBUTION-ROADMAP.md](LINUX-DISTRIBUTION-ROADMAP.md) | Isolated Debian `live-build` desktop/server + Yocto `Scarthgap` (`meta-symoneural`) embedded paths, Secure Boot, QEMU boot tests & SBOMs. |
| [MOBILE-DISTRIBUTION-ROADMAP.md](MOBILE-DISTRIBUTION-ROADMAP.md) | Apple (`xtool` -> macOS Xcode -> StoreKit/TestFlight) & Android (`android` CLI -> Gradle AAB -> Play Internal Track) staging pipelines. |
| [ENGINEERING-PREFLIGHT.md](ENGINEERING-PREFLIGHT.md) | Auto-generated output of live non-destructive verification command (`scripts/engineering_preflight.py`). |
| [EXECUTIVE-DASHBOARD.md](EXECUTIVE-DASHBOARD.md) | Unified founder overview, Commercial Opportunity Assessments, Business Review Queue (`BRQ-01`–`BRQ-04`), and resource limits. |

---

## 3. Recommended Execution Order & Priorities (Independent Assessment)

1. **Immediate High-ROI Actions (Zero New Spend):**
   - Sign in to the already-installed **Postman** plugin (`postman_postman`) and connect/unlock iPhone to run `bash /home/google/SymonStack/scripts/install_ios_portfolio.sh`.
   - Use **Class B** free local quality/security gates (`semgrep`, `trivy`, `syft`, `gitleaks`, `duckdb`) inside an **isolated tooling venv/container** (`platform/mcp/requirements-engineering.txt`) before large app factory runs.
   - Adopt **Path A/B (`Debian live-build` in rootless Podman + `QEMU`)** first for Symon Linux Workstation & Server ISOs before investing heavy cluster/disk resources into Scarthgap BitBake or Xilinx Vivado.
2. **Staged Founder Decisions (No Auto-Activation):**
   - Select only needed Class C partner plugins (**Figma**, **Linear**, **Sentry** first; defer Jira/Notion/Cloudflare/Supabase until project volume warrants).
   - Review `BRQ-01` (Paid Apple Developer Program + TestFlight/macOS archive host, plus Google Play $25 registration) and `BRQ-02` (`SymonRemix` GPL disposition) in `EXECUTIVE-DASHBOARD.md`.
