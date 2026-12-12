# SyMoNeuRaL Apple App Factory — Continuous Market Intelligence

**Last Updated:** 2026-12-12 (US App Store RSS + web research + internal IP audit)  
**Policy:** Target genuine customer utility with defensible offline/local or SymonStack-backed workflows. Reject thin AI chat wrappers and spam clones (App Review 4.2 / 4.3).

---

## 1. Live Apple App Store Chart Signals (Measured 2026-12-12)

Retrieved directly via public `itunes.apple.com/us/rss/` JSON endpoints:

| Category | Top Paid Signal | Top Free Signal | Key Structural Takeaway |
| :--- | :--- | :--- | :--- |
| **Utilities (`6002`)** | *Shadowrocket*, *Wipr 2*, *Stash*, *FORScan Lite*, *Noir* | *Cleanup: Phone Storage*, *Google Authenticator*, *TV Remote* | Paid users happily buy specialized, focused utilities upfront when network/system inspection or ad-blocking delivers crisp utility without weekly subscriptions. |
| **Productivity (`6007`)** | *TypeDraw*, *QuickBend: Conduit Bending*, *Goblin Tools*, *Things 3*, *Whisper Notes* | *Muse*, *Claude Duet*, *ChatGPT*, *Claude*, *Google Gemini* | Free top spots are dominated by frontier AI assistants; **paid productivity winners are either hyper-vertical domain tools (*QuickBend*) or one-time-buy focus tools (*Things 3*, *Goblin Tools*)**. |
| **Developer Tools (`6026`)** | *DeepHarness*, *Termix Pro: SSH/SFTP*, *Beacons Pro*, *Inspect Browser*, *Smart NFC* | *(High paid share)* | Mobile SSH, network/beacon debugging, and request inspection command strong upfront pricing (`$4.99–$19.99`). |
| **Education (`6017`)** | *AnkiMobile Flashcards* (`$24.99`), *SkyView*, *Stack the States*, *HamStudy* | *(Dominated by reference + SRS)* | Serious students & engineers pay \$10–\$25 one-time for offline-reliable, distraction-free study & computational tools. |
| **Photo & Video (`6008`)** | *2AM CAM*, *ROLLIE'S 35mm*, *Chromagraph*, *NightCap Camera* | *(Creator tools)* | Creator utilities avoiding cloud uploads and monthly subscriptions retain loyal audiences. |
| **Finance (`6015`)** | *US Debt Clock*, *Accounts 3 Checkbook*, *HP 12c Financial*, *Money Pro*, *10bii* | *(Mixed)* | Classic offline deterministic calculators (*HP 12c*, *10bii*) remain top paid sellers year after year. |

---

## 2. Verified Customer Pain Points & Monetization Opportunity

1. **Subscription Fatigue Rebellion (`Adapty`/`RevenueCat` 2026 market reports):** AI apps suffer roughly 30% faster annual subscription churn than non-AI tools; consumers aggressively audit and cancel generic \$5–\$10/month micro-utilities. **One-time Pro unlock (\$4.99–\$14.99) + optional pay-as-you-go cloud tokens** aligns directly with buyer sentiment.
2. **Offline Reliability in Field & Classroom:** Engineering, math, and field-inspection reviewers consistently 1-star modern utilities that refuse to compute without cloud connectivity or login walls.
3. **Privacy-First Local Computation:** Embedding native Swift logic (`Accelerate`/pure Swift/CoreImage/`FileManager`) keeps user files/photos private on-device ("Data Not Collected" baseline when operating offline), while optional `SymonKit` sign-in upgrades heavy symbolic math (`RavenCalc`) or AI art (`Sigils`/`Symon 27B`).
4. **Underserved iPad Pro / Engineering Ergonomics:** Desktop-grade multi-pane iPadOS utilities with instant keyboard/touch ergonomics, exportable CSV/Markdown/SVG/PNG outputs, and zero telemetry SDKs remain sparse.

---

## 3. Reusable Internal SYMON SAYS LLC Intellectual Property Inventory

| Internal Asset / Reference | Source Location | Reused In |
| :--- | :--- | :--- |
| **`SymonKit` + `SymonInference` + `SymonPalette`** | `.worktrees/app-factory/portal/app/apple/SymonKit/` | All App Factory iOS/iPadOS targets (editorial charcoal palette, TLS/loopback endpoint normalization, customer auth, SSE streaming, `/api/ravencalc`, `/api/sigils`, `/api/feedback`). |
| **Sigils Matte Algorithm (`engine/app/sigils/matte.py`)** | Flood-fill border connectivity + 1px edge choke + straight-color despill + near/far feather + `subject_fraction` check | Ported directly into pure Swift `SigilMatteEngine` inside **SigilCraft** (100% offline capable + optional `/api/sigils/*` cloud render). |
| **RavenCalc Symbolic Engine (`engine/app/ravencalc/`)** | SymPy symbolic differentiation/integration/limits/series/solving + derivation steps | Paired with pure Swift local solver inside **SpecBench** + **RavenCalc** upgrades (`PrivacyInfo.xcprivacy`). |
| **Google Drive / `SymonCloud/KEEP/` References** | `APIREVSwift62`, `ComfySwiftSDK`, `symon-old-SyMobile-main`, `Streamer` clean-room EPG/HLS design (excluding GPL `symon-tv-scripts` & `SymonRemix` GPL files) | Informs clean-room networking patterns, media guide metadata organizer concepts, and creator export tools without copying any copyleft code. |

---

## 4. Ranked Pipeline Queue (Scored 1–100 by Utility × Commercial Viability × Feasibility ÷ Maintenance)

| Rank | App ID & Bundle | Problem Solved & Target Buyer | Differentiation vs Top Competitors | Est. Effort | Monetization Strategy | Status |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| **0 (Live Staged)** | `SyMoNeuRaL` (`com.symonsays.symoneural` v2.0), `RavenCalc` (`com.symonsays.ravencalc`), `SymonControl` (`com.symonsays.control`) | Flagship AI assistant, symbolic math solver, and private operator console. | Shared `SymonKit`, Reasoning tiers, Privacy modes. | Baseline + incremental polish | Web/IAP token packs (`$9/$24/$59`); Control is internal-only | **Staged IPAs Verified** |
| **1 (Score 94)** | **SigilCraft** (`com.symonsays.sigilcraft`) — Offline Transparent Sticker & Vector Sigil Studio | Digital creators, iMessage/GoodNotes journalers & Discord/streamers pay \$6–\$10/mo to strip backgrounds and export vector/PNG stickers to the cloud. | Pure on-device border-connected chroma-key matte (`SigilMatteEngine`) + die-cut white border/shadow + geometric SVG vector composer + offline Vault + optional Symon Sigils AI cloud mode. Zero mandatory login. | Medium (`Core` + `SwiftUI` + `xtool`) | **\$6.99 One-Time Pro Unlock** + free starter geometric studio (optional Symon cloud tokens) | **Selected Next (#1)** |
| **2 (Score 92)** | **SpecBench** (`com.symonsays.specbench`) — Offline Engineering Unit, Tolerance & Scientific Solver Workbench | Engineers, makers & STEM students hate ad-filled or subscription calculators that die offline. | 9 deterministic engineering modules (Units across 8 dimensions, Electrical/RF dBm, Mechanical Torque/Stress/Thermal, Tolerance Stackup, Programmer Bitfields/Base-2/10/16) + local persisted Calculation Notebook + CSV/Markdown export + optional `RavenCalc` symbolic cloud bridge. | Medium (`Core` + `SwiftUI` + `xtool`) | **\$9.99 One-Time Pro Unlock** (free core unit converter; zero ads/subs) | **Queued (#2)** |
| **3 (Score 89)** | **PromptVault** (`com.symonsays.promptvault`) — Offline Token Estimator, Prompt Diff & Local AI Workbench | Devs/writers juggling Claude/GPT/Gemini/Symon 27B leak drafts to web wrappers and guess token/cost impact. | Exact local BPE-style/heuristic multi-model token + cost estimator, diff inspector, parameterized prompt templates, local SQLite/JSON vault, plus optional direct `SymonKit` run with `strict_local` privacy badge. | Medium | **\$7.99 One-Time Pro Unlock** or developer team pack | **Queued (#3)** |
| **4 (Score 86)** | **FocusLedger** (`com.symonsays.focusledger`) — Local Pomodoro/Time-Block Timer & Freelance Invoice Ledger | Freelancers & deep-work users resent paying \$8/mo for simple timers + CSV billing logs. | Zero-account persistent timer state machine, project rate tracking, daily/weekly rollup, instant Markdown/CSV client timesheet export. | Small–Medium | **\$4.99 One-Time Purchase** | **Queued (#4)** |
| **5 (Score 84)** | **LocalPulse** (`com.symonsays.localpulse`) — LAN Node, TLS Certificate & HTTP/REST Health Monitor | Self-hosters, DevOps & indie devs need fast mobile checks for local GPU boxes, TLS expiry, and latency without heavyweight SaaS agents. | Uses iOS local-network permissions for real TCP/HTTPS latency & header probes, alert threshold presets, JSON diff snapshots, optional `SymonControl` host link. | Medium | **\$6.99 One-Time Pro** / Homelab Bundle | **Queued (#5)** |
| **6 (Score 80)** | **FieldSnap** (`com.symonsays.fieldsnap`) — On-Device EXIF Stripper, Print Aspect Crop & Receipt CSV Vault | Privacy-conscious sellers, contractors & travelers share GPS EXIF accidentally or wrestle bloated apps to prep marketplace/expense photos. | Zero-cloud EXIF metadata inspector & stripper, batch aspect framing (`4:5`, `16:9`, square, die-cut), offline expense ledger export. | Medium | **\$4.99 One-Time Purchase** | **Queued (#6)** |

*Continuous discovery rule:* Whenever unstarted queue items drop below **3**, `symon_app_factory.py` refreshes public App Store RSS charts, runs authorized market synthesis (`agy` + search/catalog dedup check), and appends the next highest-scoring non-duplicative candidate automatically.
