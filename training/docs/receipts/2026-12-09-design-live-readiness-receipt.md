# Design-Live Unification, Chat Stop Fix, Commercial Readiness & Rollback Receipt (2026-12-09)

- **Host / Filesystem:** `symon` (`/home/google/SymonStack` on `/dev/nvme0n1p3`, `ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`)
- **Active Live Prior Release (running in `symonstack.service` `MainPID=14473`):** commit `a555348bd11716771c47f314e23bf85db403e62b` + live `portal/web/dist/` (`2026-12-08 22:12:16`)
- **Previous Local `main` Tip:** `f0c31d657a71a041ea5f24c6c840d447f01d4c5c`
- **Tested Code Commit SHA:** `1ae310a88c9e47e8d8c634badbe2a5b866028121` (`main`)
- **Live Deployment Status:** **STOPPED BEFORE DEPLOY/RESTART** — live `portal/web/dist/` (`2026-12-08 22:12:16`), `symonstack.service`, and `minio.service` were NOT modified or restarted. No `git push`, PR merge, GPU training, model swap, or real Stripe charges occurred.

---

## 1. Summary of Changes

### Site-Wide Design Preview Unification & Retirement
- Applied the shared Apple-dark Design Preview shell (`AppShell`, `SiteDrawerNav`, `TopBar`/`Toolbar`, `BottomTabBar`, `theme.css`, `apple-dark.css`) across **Overview** (`/`), **Architecture** (`/architecture/`), **Gallery** (`/gallery/`), **Pricing** (`/pricing/`), **SymonChat** (`/symonchat/`), **Learn** (`/learn/`), **Portal & Training** (`/portal/`, `/portal/{system,advanced,mcp}/`, `/symontraining/`), and **Administration** (`/administration/{users,billing,routes,sessions,minio}/`).
- Retired standalone **Design Preview** (`portal/web/src/pages/DesignPreviewPage.jsx` deleted; `Tools` drawer group removed; `/design-preview` and `/design-preview/` return `301` → `/`).
- Added bookmarkable **Gallery** (`/gallery/`, [GalleryPage.jsx](../../../portal/web/src/pages/GalleryPage.jsx)) separate from Overview; displays an honest empty-media status until approved raster visuals are placed in `portal/web/public/gallery/`, without recycling the retired developer showcase or exposing internal ports/paths.
- Tightened Overview (`/`, [LandingPage.jsx](../../../portal/web/src/pages/LandingPage.jsx)) around a single clear **Chat with Symon** CTA (`#btn-home-chat-symon`), removing duplicate cards, filler, and guest-trial copy.

### Complete Removal of 3-Message Guest Trial
- Removed all guest-trial UI, quota banners, copy, and server handlers (`GET /api/chat/guest-status`, `POST /api/chat/guest`, and `_GUEST_*` helpers deleted from [engine/api/app.py](../../../engine/api/app.py)).
- Enforced unconditional HTTP `401` for anonymous requests on `POST /v1/chat/completions` (accepts authenticated session cookie or valid admin Bearer token only).
- Signed-out visitors opening `/symonchat/` receive a finished Design Preview sign-in/create-account card (`#sc-auth-view[data-auth-state="signed-out"]`) with zero generation composer and return directly to Chat after signing in. Signed-in streaming, history, plugins, and Stripe sandbox billing/top-ups remain intact.

### `"Hello"` Raw Control-Tag (`<|im_end|>`) Release Blocker — Root Cause, Fix & Honest Hold
- **Root cause (reproduced verbatim on live `127.0.0.1:9200`):** `fineweb_322m_hf/tokenizer_config.json` defines no `chat_template` and GPT-2 BPE only has `<|endoftext|>` (`50256`) as EOS. Because the GGUF declares `qwen3` architecture, `llama-server /v1/chat/completions` injected ChatML `<|im_start|>`/`<|im_end|>` tokens into the FineWeb base model with no stop sequence, producing `8× <|im_end|>\n` (`finish_reason="length"`, `64/64` tokens).
- **Fix ([chat_guard.py](../../../engine/api/hooks/chat_guard.py), [cpp_hook.py](../../../engine/api/hooks/cpp_hook.py), [model_hook.py](../../../engine/api/hooks/model_hook.py)):**
  - Switched C++ serving to `/v1/completions` with native `User: ...\nAssistant:` formatting, explicit `NATIVE_STOP_SEQUENCES` (`\nUser:`, `\nHuman:`, `\nSystem:`, `<|endoftext|>`, `<|im_end|>`, `<|im_start|>`), `repeat_penalty=1.15`, and chunk-boundary-safe `StreamingStopGuard` (wired into both C++ and PyTorch SSE streams).
  - Verified zero raw control tags — including `<|im_end|>` split character-by-character across chunks — in unit tests (`test_chat_stop_and_no_guest.py`), `18/18` read-only evaluation probes, and live `:9200` stream/non-stream probes.
- **Commercial Chat Release Gate: `HOLD`:** Although raw control tags are eliminated, the currently served `17k` FineWeb base GGUF still fails commercial chat quality (loops on `"Hello"` with `finish=length`, fails factual/instruction/Python tasks). Do NOT promote or claim commercial readiness until a commercially cleared, higher-step SFT candidate passes held-out evaluation and export/serving validation.

### Portal Commercial Readiness Workflow & Project-Local Reproducibility
- Replaced the mobile-overlapping `portal/index.html` UI at `/portal/*` and `/symontraining/` with native React [PortalPage.jsx](../../../portal/web/src/pages/PortalPage.jsx) inside `AppShell` (server-side Flask admin auth preserved; legacy `portal/index.html` kept on disk for fallback).
- Default tab is **Commercial Readiness** (backed by strictly admin-gated `GET /api/admin/readiness` reading [2026-12-09-commercial-readiness-eval.json](2026-12-09-commercial-readiness-eval.json)):
  1. **Evaluated existing candidates first** (`17k` served GGUF CPU Q8_0 vs. `36k` FineWeb base PyTorch CPU fp32 vs. `repro-36k` 100-step SFT Baseline A PyTorch CPU fp32; Baseline B explicitly shown as bit-exact repeatability evidence `267/267` model + `798/798` AdamW tensors, NOT a second quality candidate; runtime differences recorded explicitly).
     - Baseline A proved assistant-masked SFT teaches clean stopping on `"Hello"` (`finish=stop`, `34` tok, `0` tags) and multi-turn recall (`"My favorite number is 7."`), but 100 steps / 1,889 rows remains below commercial bar on factual, 3-color instruction formatting, and Python tasks.
  2. **One bounded recommended next action:** After dataset provenance clearance, freeze a fixed `20,000`-dialogue offline SFT manifest (`95/5` prompt-group split) under gitignored `sft_chat_322m/data/` and run one bounded `1,500`-step reproducible SFT from `36k` `best.pt` (`aa7df6d5...`) into gitignored `sft_chat_322m/runs/repro-36k/sft-20k-1500steps`.
  3. **Visible manual release gates:** Dataset/tokenizer/model commercial-use provenance explicitly flags `HuggingFaceH4/ultrachat_200k` (`REVIEW REQUIRED` — MIT repo containing OpenAI synthetic generations); held-out quality & safety/privacy (`BLOCKING HOLD`); reproducible checkpoints (`PASSED — BASELINE PROVED`); export/serving validation (`PENDING CANDIDATE`).
- Moved research/batch GPU jobs into admin-only **Portal → Advanced** (`/portal/advanced/`) preserving scripts, checkpoints, CLI access, single-GPU guard, and SIGINT recovery. All 7 planned tracks render explicitly as `PLANNED · NOT RUNNABLE` with `0` Run buttons. Kept **Learn** (`/learn/`) distinct from batch GPU training.
- Updated [repro_sft.py](../../symon-322m-instruct/sft/repro_sft.py) and [REPRO_SFT.md](../../symon-322m-instruct/sft/REPRO_SFT.md) *(historically `SymonTraining/learn_by_interaction/sft_chat_322m/`)* so documented gitignored in-project paths (`sft_chat_322m/{data,runs}/`, checked via `git check-ignore`) are supported instead of RAM-backed `/tmp`, while tracked in-repo paths remain refused.

### Administration Tabs & MinIO Read-Only Browser
- Added the finished Design Preview `Toolbar` tab strip (`Users`, `Billing`, `Routes`, `Sessions`, `MinIO`) synced to direct URLs, browser Back/Forward, reload, and mobile `BottomTabBar`, keeping all user, billing, route, session, invite, `?next=`, and admin-gated read-only MinIO (`GET /api/admin/minio/checkpoints`) behavior intact with zero private path/port/credential leakage.

---

## 2. Verification Results

| Check | Result | Environment & Notes |
| :--- | :---: | :--- |
| Full CPU + Browser Suite (`tests/test_*.py`) | **69 / 69 OK** (`35.7s`) | `CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python -m unittest discover -s tests -p "test_*.py" -v`; isolated temp Vite build (live `portal/web/dist/` untouched); Linux Headless Chromium CDP (`320px`, `390px`, `1280px`) |
| Deploy & Rollback Preflight (`scripts/test-preflight.sh`) | **23 pass, 0 fail** | Includes real systemd T5/T6, same-tree `WT == LIVE` T18, full round-trip T19, and T20 true active-prior-release snapshot + non-mutating `--dry-run` + rollback |
| Live `127.0.0.1:9200` `"Hello"` stream & non-stream check | **0 raw tags (`tags=False`)** | Verified `cpp_chat_completion` and `cpp_chat_completion_stream` directly against live `llama-server` |
| Read-only 3-candidate evaluation (`2026-12-09-commercial-readiness-eval.json`) | **18 / 18 probes `0` tags** | `81.4s`; zero GPU training, zero checkpoint mutation |
| Deploy `--dry-run` (`scripts/deploy-react-flask.sh --dry-run`) | **Exit 14 (expected fail-closed)** | Confirmed stale `dist/` refusal before rebuild with zero writes |
| Active prior-release snapshot + rollback `--dry-run` | **Exit 0 (`DRY_RUN_IMMUTABLE_OK`)** | Snapshot `.deploy-backup/prior-active-a555348` extracted `18` files + `portal/web/src` from `a555348` + live `2026-12-08` `dist/`, marked `engine/api/hooks/chat_guard.py` for removal; `--dry-run` verified zero writes |
| Markdown link & anchor audit (`PROJECT-MAP.md`, `FILE-INVENTORY.md`) | **0 broken** | Verified on disk |

> **Hardware / browser limitation note:** Mobile layout checks (`320x568`, `390x844`) ran in Linux Headless Chromium mobile emulation, and `36k` / `repro-36k` candidate evaluations ran read-only on PyTorch CPU float32. Real **iPhone Safari** interaction (keyboard-safe composer, touch scrolling, safe-area insets, live HTTPS session flows) must be verified by Garrett after an approved rollout.

---

## 3. Captured Verification Screenshots

Stored outside Git under `/home/google/.gemini/antigravity/brain/4b561466-5121-45db-a21b-470307ccc870/screenshots/` (visually inspected after final polish):
- Overview: `01_overview_320px.png`, `01_overview_390px.png`, `01_overview_1280px.png`
- Gallery: `02_gallery_390px.png`
- SymonChat (signed-out sign-in gate & signed-in metered stream): `03_chat_signed_out_390px.png`, `04_chat_signed_in_390px.png`
- Portal Commercial Readiness & Advanced: `05_portal_readiness_320px.png`, `05_portal_readiness_390px.png`, `05_portal_readiness_1280px.png`, `06_portal_advanced_1280px.png`
- Administration → MinIO (all 5 tabs fit cleanly at `320px`, `390px`, `1280px`): `07_admin_minio_320px.png`, `07_admin_minio_390px.png`, `08_admin_minio_1280px.png`

---

## 4. Approved Deployment & True Prior-Release Rollback Commands

Pre-captured active-prior-release rollback snapshot (gitignored): `/home/google/SymonStack/.deploy-backup/prior-active-a555348`

```bash
# Deploy (ONLY after explicit rollout approval):
cd /home/google/SymonStack
make build-web
bash scripts/deploy-react-flask.sh --dry-run
PRIOR_COMMIT=a555348bd11716771c47f314e23bf85db403e62b bash scripts/deploy-react-flask.sh

# Rollback to exact prior live release (a555348 + 2026-12-08 dist/) if needed:
BACKUP=/home/google/SymonStack/.deploy-backup/prior-active-a555348 bash scripts/rollback-react-flask.sh --dry-run
BACKUP=/home/google/SymonStack/.deploy-backup/prior-active-a555348 bash scripts/rollback-react-flask.sh
```
