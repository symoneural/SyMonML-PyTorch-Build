# SyMoNeuRaL Local Reconciliation Log — 2026-12-08

## 1. Host, Disk & Baseline Snapshot (Recorded Before Any Changes)

- **Date (local):** `2026-12-08` (EST / UTC-5)
- **Hostname:** `symon`
- **Machine ID:** `16528b8b01044c3197f5b38bdc3e6a95`
- **Filesystem:** `/home` on `/dev/nvme0n1p3` (`ext4`), UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`
- **Live Git Root:** `/home/google/SymonStack` (`git@github.com:symoneural/SyMonML-PyTorch-Build.git`)
- **Live `main` & `origin/main` SHA (before):** `a555348bd11716771c47f314e23bf85db403e62b`
- **Worktrees (before):** `/home/google/SymonStack` (`main`) only
- **Live dirty entries (before, left completely untouched):** 17 paths — 14 modified (`portal/run_portal.sh`, `bridges/symon-mcp/run_mcp_http.sh`, `bridges/symon-mcp/run_mcp_stdio.sh`, `engine/api/set_password.sh`, `SymonTraining/deploy/requirements.txt`, and 9 `SymonTraining/**/run.sh` scripts), 1 staged rename (`symonstack.service -> systemd/symonstack.service`), and 2 untracked (`Makefile`, `requirements.txt`).
- **Active services / side processes (left untouched):** `symonstack.service` (`engine/api :9100`, `llama-server :9200`, `bridges/symon-mcp :9300`, `portal/flask_app.py :8000`), `symon-links.service` (`:65080`), `rclone` mount, `tmux` session `claude-symoneural-admin` (`PID 1485`). Zero active training jobs (`RTX 5070 Ti: 284 / 16303 MiB, 0% util`).
- **Verified FineWeb 36k input checkpoint (preserved untouched):**
  - Path: `/home/google/SymonStack/SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt`
  - Size: `747,298,345` bytes
  - SHA-256: `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a`
- **Separate Integration Worktree:** `/home/google/SymonStack-reconcile-20261208`
- **Integration Branch:** `reconcile/2026-12-08-integration` (branched from `origin/main` @ `a555348bd11716771c47f314e23bf85db403e62b`; upstream tracking unset to prevent accidental push)

---

## 2. Source Inventory (GitHub Refs, PRs #1–#4, Review Branches, Local Changes & Side Jobs)

| Source | Ref / Path | SHA / Artifact | What It Changes | Status | Action Taken |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **PR #1** | `refs/pull/1/head` / `origin/review/landing-chat-tab-guest-trial` | `83aec8f2111afae2e376e41fa498eec50af7a14b` | React+Flask portal, guest trial, deploy/rollback preflight scripts, tests | **Already present** (ancestor of `origin/main` via `95b6cc8`) | Verified via `git merge-base --is-ancestor`; skipped |
| **PR #2** | `refs/pull/2/head` / `origin/review/full-stack-audit-pass` | `dbd36b5d578790866cdf2f3c10feae5d579f99f9` | Security & crash-safety audit (`train_bin.py`, SHA-256 `sync_artifacts.sh`, `/mcp` gate, `flask_app.py`) | **Already present** (ancestor of `origin/main`) | Verified via `git merge-base --is-ancestor`; skipped |
| **PR #3** | `refs/pull/3/head` / `origin/docs/symonstack-readme` | `b32b16d152c11bdddab7e72cd16526e7284e92d2` | Architecture & workflow documentation update in `README.md` | **Already present** (ancestor of `origin/main` via `73fbe86`) | Verified via `git merge-base --is-ancestor`; skipped |
| **PR #4** | `refs/pull/4/head` / `origin/review/reproducible-chat-sft` | `4238e4260e4d3c0742f1bb528cd0a147377b0a0d` | Adds `SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md` and `repro_sft.py` (reproducible 36k -> Chat SFT baseline runner with SHA-256 & split-overlap guards) | **Unique** (1 commit ahead of `origin/main`) | **Merged locally** (`git merge --no-ff` -> `aa971e8`), preserving commit `4238e426` provenance |
| `review/ben-rehearsal-ready` | `origin/review/ben-rehearsal-ready` | `da7c63efdd5af29c25283bb8e3ca67307900986d` | Atomic Stripe fulfillment & unified metering | **Already present** (ancestor of `origin/main`) | Skipped |
| `review/graphite-account-access` | `origin/review/graphite-account-access` | `d840736cc79597b459fbcf63c5cd790091feee12` | Graphite UI & reviewed route access | **Already present** (ancestor of `origin/main`) | Skipped |
| `review/graphite-checks-wallet-stub` | `origin/review/graphite-checks-wallet-stub` | `f3a94af7fd434a7c07b706113a506d5df7f9beff` | Rerunnable graphite browser checks & wallet 402 stub tests | **Already present** (ancestor of `origin/main`) | Skipped |
| `review/react-flask-preview` | `origin/review/react-flask-preview` | `37ae79345bd66ea62ffa36d8bf1ea1c63b29d362` | Unified React AppShell preview | **Already present** (ancestor of `origin/main`) | Skipped |
| **Live checkout local cleanup (Part 1)** | `/home/google/SymonStack` (`portal/run_portal.sh`, `bridges/symon-mcp/run_mcp_{http,stdio}.sh`, `engine/api/set_password.sh`, `symonstack.service -> systemd/symonstack.service`) | Uncommitted on live `a555348` | Consistent `.venv/bin/python` resolution in stack launchers; consolidates systemd unit under `systemd/` | **Unique (local finished code)** | Read-only copied into worktree & committed (`c955a98`); live checkout untouched |
| **Live checkout local cleanup (Part 2)** | `/home/google/SymonStack` (`Makefile`, `requirements.txt`, `SymonTraining/deploy/requirements.txt`, 9 `SymonTraining/**/run.sh` scripts) | Uncommitted on live `a555348` | Unified root `Makefile` & `requirements.txt`; fixes backtick execution bug in 7 planned stubs; activates `sft_chat_322m/run.sh` & `quant_serve_322m/run.sh` dispatchers | **Unique (local finished code)** | Read-only copied into worktree & committed (`e6334e5`); live checkout untouched |
| Local side job `4c345a8e` | `/home/google/.claude/jobs/4c345a8e/` | Dec 8 2026 (`pr-body.md`, `pr-audit-body.md`, draft deploy/rollback scripts, probe scripts, dist backups) | Operational drafts/backups for PR #1 and PR #2 | **Superseded / Already present** | Not imported or executed |
| Older local side jobs (13 jobs, Dec 5) & `~/session-export-*` | `/home/google/.claude/jobs/{26c6afca,2f2f6409,337e6483,37881b3f,50269cb6,53011edc,5d8e2b5a,976810e3,b004dc7b,b6106a12,c3299048,ca9838cb,d88802f5}`, `/home/google/session-export-*` | Pre-SymonStack Dec 5 system/host tasks | Unrelated host administration & session archive exports | **Unrelated** | Excluded |
| Local share folder | `/home/google/share/*` | Private network sheets, live-host architecture notes with public IP/PIDs, prompt file | Private operational host documentation | **Private data / Out of scope** | Excluded from Git |

---

## 3. Blockers & Inaccessible Sources Recorded

1. **`gh` CLI (`github.com` REST/GraphQL API):** Inaccessible — cached OAuth tokens in `/home/google/.config/gh/hosts.yml` (`symonsaycode`, `SyMoNSaYsLLC`) returned `HTTP 401: Requires authentication`.
2. **`github-mcp_github` MCP (`list_pull_requests`):** Inaccessible — returned `HTTP 403: The 'symoneural' organization forbids access via a fine-grained personal access tokens if the token's lifetime is greater than 366 days` (PAT ID `24371582`).
   - *Mitigation:* Read-only SSH Git (`git ls-remote origin` + `git fetch origin`) succeeded completely and provided authoritative commit SHAs and full Git objects for `refs/pull/1..4/head` and every remote branch. Only non-Git PR review comment prose on GitHub remained unreadable via API.
3. **External cloud side jobs (not exported to SYMON):** No authorized cloud-job API or additional exported artifacts beyond `/home/google/.claude/jobs/` and `/home/google/share/` were accessible on SYMON.

---

## 4. Non-Destructive Integration Summary

- **No push, no remote merge, no branch deletion, no deploy, no service restart, no training/export/model switch.**
- **Zero conflicts** encountered across all local integrations.
- Live checkout `/home/google/SymonStack` verified byte-identical before and after (see paired test receipt `docs/reconciliation/2026-12-08-test-receipt.md`).
