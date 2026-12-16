# SyMoNeuRaL / Symon Says LLC — Shared Engineering Instructions

Apply these rules across all SyMoNeuRaL agents, subagents, skills, worktrees, and scheduled automation loops.

## 1. Executive Business Priorities
1. **Protect live production, customers, and revenue first** (`https://symoneural.com/`, `symonstack.service`, `symon-links.service`, `minio.service`, active auth/billing/WAL SQLite databases, Caddy TLS).
2. **Finish and commercialize the highest-readiness products** (`Symon 27B` web/API, `SyMoNeuRaL`, `SymonControl`, `RavenCalc`, `SymonTV`).
3. **Build reusable company IP & infrastructure** (`SymonKit`, unified MCP gateway, reproducible build/storage/verification pipelines).
4. **Assess and capture commercially viable new opportunities** using verified cost, licensing, and market evidence.
5. **Reserve experimental R&D** (`symoneural-os`, `symonML-miner` XC7010 firmware, experimental SDKs) for bounded, measurable milestones.

- **Governance:** **Garrett** owns engineering and technical architecture; **Ben** owns business and financial decisions. Keep non-urgent proposals in `docs/EXECUTIVE-DASHBOARD.md` (Business Review Queue) instead of interrupting execution. Separate verified facts, estimates, and proposals.

## 2. SymonCloud 30 TB Global Development Storage Policy
- **Primary long-term storage:** Existing `symoncloud:` rclone remote (30 TB Google Drive tier, mounted at `/home/google/symoncloud`, organized under `symoncloud:SymonDev/`).
- **Local NVMe execution tier:** Keep active runtimes, dependencies, temporary build caches, and compilation scratch on local disk (`/home`, `/tmp`, `/SymonCloud`), then sync completed artifacts to SymonCloud with `bash /home/google/SymonStack/scripts/symoncloud_storage.sh push ...`.
- **Verify before reclaiming local space:** Confirm transfer completion, server-side SHA-256 match, catalog update (`SymonDev/_catalog/catalog.json`), and recoverability (`restore-test`) before deleting any temporary build output. Never delete unique source code or unverified artifacts.
- **Disk threshold guard:** Development loops and large builds MUST run `bash /home/google/SymonStack/scripts/symoncloud_storage.sh guard --needed-gb <N>` first and pause automatically if exit code `75` is returned.
- **Production Exclusion (Strict):** Never relocate, modify, or interfere with live production paths (`/home/google/SymonStack/engine/api/data`, `portal/web/dist`, `/MinIO`, `/SymonCloud/cache`, `/etc/caddy`, `/var/lib/lockdown`, `~/.config/symon`).
- **Secret & Customer-Data Upload Ban:** Never upload `.env*`, API keys, `.p8`/`.pem`/`.key`/`.keystore`, SSH keys, Apple lockdown plists, Stripe/Twilio secrets, or customer SQLite databases to general development storage (`symoncloud_storage.sh` enforces this).

## 3. Autonomous Development Boundaries
- **Execute autonomously (use Git commits/worktrees + concise work logs):** routine code edits, refactoring, documentation, local Swift/Python/Node builds, unit/integration tests, dependency updates inside isolated dev `.venv`/`node_modules`/`.build`, offline IPA signing/staging, and verified `symoncloud:SymonDev` artifact sync.
- **Mandatory manual approval required BEFORE acting:**
  - Production infrastructure, firewall, SSH, systemd, Caddy, or database changes.
  - Destructive deletions of unique source, baselines, or repositories.
  - Financial transactions, live Stripe pricing/account changes, paid subscriptions, or Apple Developer Program enrollment.
  - New external account authorizations or credential generation.
  - Public application/App Store/Play Store releases.
  - Accessing/modifying security-sensitive credentials (`~/.config/symon`, `.p8` keys, `/var/lib/lockdown`).

## 4. Engineering Completeness & References
- Every product release requires: working functionality, verified provenance (`placement-triage`), reproducible build command, automated tests, security & license review, docs, versioned SymonCloud artifact, and rollback/recovery path.
- Executive overview & project registry: [`docs/EXECUTIVE-DASHBOARD.md`](docs/EXECUTIVE-DASHBOARD.md)
- Portfolio storage skill: [`.agents/skills/symoncloud-storage/SKILL.md`](.agents/skills/symoncloud-storage/SKILL.md) (mirrored at `~/.agents/skills/symoncloud-storage/SKILL.md`)

## 5. Permanent Architectural Standard
- **Always-active workspace rule:** [`.agents/rules/architecture.md`](.agents/rules/architecture.md) applies recursively across every layer of SymonStack (`root/init`, `config/deps`, `APIs/contracts`, `engines/runtimes`, `apps/libs`, `classes/functions/imports/data`, `frontend/native UIs`, and `tests/packaging/deploy`) regardless of active model or harness.
- **Functional ownership over feature grouping:** Place capabilities into the authoritative root functional layers (`shared/`, `engine/`, `portal/`, `bridges/`, `training/`, `platform/`, `scripts/`, `tests/`, `docs/`, `systemd/`, `firmware/`, `.agents/`) rather than creating parallel initiative hierarchies, while preserving genuinely independent packages, native apps, and upstream trees.
- **Cross-agent entrypoints:** [`AGENTS.md`](AGENTS.md) is the single authoritative root governance file discovered natively by Antigravity and Codex, while Claude Code inherits workspace discovery via the global `~/.claude/CLAUDE.md` reference block (`symon-says-llc-global-ops-20261212`). Never create project-level `CLAUDE.md` or `GEMINI.md` files or symlinks, and never duplicate instructions across provider-specific copies.
- **Methodology skill & coverage ledger:** Consult [`.agents/skills/symoneural-architecture/SKILL.md`](.agents/skills/symoneural-architecture/SKILL.md) and [`docs/ARCHITECTURAL-COVERAGE-REGISTER.md`](docs/ARCHITECTURAL-COVERAGE-REGISTER.md) before placing new code, decomposing monoliths, tagging/reconciling `TEMP-SCAFFOLD` items, or signing off changes beyond functional tests.
- **Non-clobber reconciliation:** Preserve working contracts, upstream/third-party trees, and existing domain skills (`platform/skills/`).

## 6. Progressive Development & Contemporaneous Git Checkpoints
- **Progressive reconciliation skill:** Apply [`.agents/skills/symoneural-progressive-development/SKILL.md`](.agents/skills/symoneural-progressive-development/SKILL.md) continuously across Python, C/C++, JS/TS, Swift/SwiftUI, Kotlin/Java, APIs, AI/ML, OS/embedded, DBs, and shell workflows: establish ownership first, relocate exploratory code to its rightful layer, remove superseded scaffolding, and let architecture govern implementation.
- **Contemporaneous local commits:** Follow [`.agents/rules/git-checkpoints.md`](.agents/rules/git-checkpoints.md): a commit is a recoverable milestone, not a release. Stage only files for the current coherent task, commit immediately upon completion, preserve unrelated work, never rewrite history or bypass hooks, and keep implementation checkpoints local until validation/deployment approval.

## 7. Multi-Agent Coordination (Claude = integrator, Neon = contributor)
- **Claude Code is the integrator.** It owns `main`: it reviews and merges contributor commits, deploys (per §3), and pushes. Pushes happen only with Garrett's explicit approval.
- **Neon (Antigravity) is a contributor.** It works only in `.worktrees/neon` on a branch named `neon/<topic>`, commits there, and hands those commits to Claude for review. Neon never commits on `main`, never merges, never pushes, never deploys, never restarts services, and never uses the GPU (no model loading, no GPU tests or benchmarks).
- **Before starting any task, both agents:** run `git fetch`; read `.agents/STATUS.md`; run `git log --oneline -5 main`; then add a claim line `agent | task | files or folders | branch | started (UTC)`. Don't start work on files another agent has claimed. Remove your claim when the work is committed (Neon: when it is handed to Claude).
- `.agents/STATUS.md` is local coordination only and is never committed (it is git-ignored).
