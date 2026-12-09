# SyMoNeuRaL SymonStack — Project Map and Operations Guide

Canonical front door for `/home/google/SymonStack` on **SYMON** (`ext4` UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`).
Every command below works in a normal shell starting from `cd /home/google/SymonStack` with **no chat transcript or IDE context**. Every link below is project-relative and verified on disk.

> **Status Tags:** `CURRENT` = latest verified code or artifact · `CURRENTLY SERVED` = active in live `symonstack.service` · `NOT DEPLOYED` = verified on disk, not promoted to live chat · `REFERENCE-ONLY` = older/historical record (kept intact, never overwritten) · `PLANNED` = roadmap track with checklist.

---

## Quick Navigation
1. [Where Everything Important Lives (Checkpoints, Optimizer State, Data, Exports)](#1-where-everything-important-lives-checkpoints-optimizer-state-data-exports)
2. [Reproducibility Provenance and What Was Actually Proved](#2-reproducibility-provenance-and-what-was-actually-proved)
3. [Runbook A — Build and Environment Setup](#3-runbook-a-build-and-environment-setup)
4. [Runbook B — Run Stack, Services and Host GPU Compute Mode](#4-runbook-b-run-stack-services-and-host-gpu-compute-mode)
5. [Runbook C — Train, Resume, Evaluate and Live-Teach Models](#5-runbook-c-train-resume-evaluate-and-live-teach-models)
6. [Runbook D — Export and Quantize Models (HF and GGUF)](#6-runbook-d-export-and-quantize-models-hf-and-gguf)
7. [Runbook E — Deploy, Update and Rollback Web and API](#7-runbook-e-deploy-update-and-rollback-web-and-api)
8. [Runbook F — MinIO S3 Artifact Sync](#8-runbook-f-minio-s3-artifact-sync)
9. [Runbook G — Auth, Administration, Site Navigation and Stripe Billing](#9-runbook-g-auth-administration-site-navigation-and-stripe-billing)
   - [Site Navigation and Page-and-Permission Map](#site-navigation-and-page-and-permission-map)
10. [Runbook H — Automated Tests and Verification](#10-runbook-h-automated-tests-and-verification)
11. [Receipts, Machine-Specific Dependencies and Full Inventory](#11-receipts-machine-specific-dependencies-and-full-inventory)

---

## 1. Where Everything Important Lives (Checkpoints, Optimizer State, Data, Exports)

Every training track writes two files with distinct purposes (details in [CHECKPOINTS_PT_GUIDE.md](SymonTraining/docs/CHECKPOINTS_PT_GUIDE.md)):
- **`best.pt` (~713 MiB):** Inference `bfloat16` model weights **only** — use for evaluation, sampling, export, or initializing a new stage (`--init-from`). Does **not** contain optimizer state.
- **`latest.pt` (~3.6 GiB):** **Contains full FP32 weights + AdamW optimizer state (`optimizer_state_dict`)** + step/metrics (+ RNG state in `train_bin.py`) — use **only** to resume an interrupted run (`--resume`). Crash-safe writes in `train_bin.py` also keep `latest.pt.prev` as a fallback.

### Core Source and Launcher Map

| Area | Status | Key Source Files and Launchers |
| :--- | :--- | :--- |
| **Root Ops and Docs** | `CURRENT` | [Makefile](Makefile) · [README.md](README.md) · [PORTS.md](PORTS.md) · [requirements.txt](requirements.txt) · [SymonStack.code-workspace](SymonStack.code-workspace) |
| **Stack Launchers and Units** | `CURRENT` | [scripts/start_stack.sh](scripts/start_stack.sh) · [scripts/ports.sh](scripts/ports.sh) · [scripts/snapshot-prior-release.sh](scripts/snapshot-prior-release.sh) · [scripts/deploy-react-flask.sh](scripts/deploy-react-flask.sh) · [scripts/rollback-react-flask.sh](scripts/rollback-react-flask.sh) · [scripts/lib/preflight.sh](scripts/lib/preflight.sh) · [systemd/symonstack.service](systemd/symonstack.service) |
| **Engine (`:9100`, `:9200`, `:9000`)** | `CURRENTLY SERVED` | [engine/api/app.py](engine/api/app.py) · [chat_guard.py](engine/api/hooks/chat_guard.py) · [connector_hook.py](engine/api/hooks/connector_hook.py) · [cpp_hook.py](engine/api/hooks/cpp_hook.py) · [engine/api/run_api.sh](engine/api/run_api.sh) · [engine/cpp/build_llama_server.sh](engine/cpp/build_llama_server.sh) · [engine/cpp/run_llama_server.sh](engine/cpp/run_llama_server.sh) · [engine/storage/README.md](engine/storage/README.md) |
| **MCP Bridge (`:9300`)** | `CURRENTLY SERVED` | [bridges/symon-mcp/http_server.py](bridges/symon-mcp/http_server.py) · [bridges/symon-mcp/tools.py](bridges/symon-mcp/tools.py) · [bridges/symon-mcp/run_mcp_http.sh](bridges/symon-mcp/run_mcp_http.sh) · [bridges/symon-mcp/run_mcp_stdio.sh](bridges/symon-mcp/run_mcp_stdio.sh) |
| **Web Portal (`:8000`)** | `CURRENTLY SERVED` | [portal/flask_app.py](portal/flask_app.py) · [portal/run_portal.sh](portal/run_portal.sh) · [destinations.js](portal/web/src/nav/destinations.js) · [SiteDrawerNav.jsx](portal/web/src/components/SiteDrawerNav.jsx) · [GalleryPage.jsx](portal/web/src/pages/GalleryPage.jsx) · [PortalPage.jsx](portal/web/src/pages/PortalPage.jsx) · [portal/web/src/](portal/web/src/) · [portal/index.html](portal/index.html) · [portal/server.py](portal/server.py) |
| **Training and Export Code** | `CURRENT` | [train_bin.py](SymonTraining/learn_by_bin/train_bin.py) · [config_322m.py](SymonTraining/learn_by_bin/config_322m.py) · [transformer_322m.py](SymonTraining/learn_by_bin/transformer_322m.py) · [train_sft.py](SymonTraining/learn_by_interaction/sft_chat_322m/train_sft.py) · [repro_sft.py](SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py) · [export_hf_and_gguf.py](SymonTraining/deploy/export_hf_and_gguf.py) |

### Checkpoints and Optimizer-State Map

| Artifact | Status | Optimizer State? | Verified In-Project Path and Metrics |
| :--- | :--- | :---: | :--- |
| **36k FineWeb Base (`best.pt`)** | `CURRENT BASE · NOT DEPLOYED` | No (`bf16` weights) | [best.pt](SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt) · `36,000` steps, `4.70B` tok, `best_val_loss 2.908` · [run_summary.json](SymonTraining/learn_by_bin/fineweb_322m/checkpoints/run_summary.json) |
| **36k FineWeb Base (`latest.pt`)** | `CURRENT BASE · RESUMABLE` | **YES (AdamW + RNG)** | [latest.pt](SymonTraining/learn_by_bin/fineweb_322m/checkpoints/latest.pt) (`3.60 GiB`) · [fineweb_322m.log](SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log) |
| **36k -> Chat SFT Baseline A** | `CURRENT SFT BASELINE · NOT DEPLOYED` | `latest.pt`: **YES (AdamW)** | [best.pt](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt) · [latest.pt](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/latest.pt) · `100` steps, `val_loss 1.7091` (`ppl 5.52`) · [manifest.json](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/manifest.json) · [result.json](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/result.json) · [training.log](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/training.log) |
| **36k -> Chat SFT Baseline B** | `CURRENT REPEAT · NOT DEPLOYED` | `latest.pt`: **YES (AdamW)** | [best.pt](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/best.pt) · [latest.pt](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/latest.pt) · measured 100% bit-exact to A · [manifest.json](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/manifest.json) · [result.json](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/result.json) · [training.log](SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/training.log) |
| **Live C++ GGUF (`q8_0`)** | `CURRENTLY SERVED` (`:9200` CPU) | No (quantized GGUF) | [fineweb_322m_hf_q8_0.gguf](SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q8_0.gguf) (`329 MiB`, exported Dec 7 from 17k base) |
| **Other Exports (`f16`, `q4_k_m`, HF)** | `REFERENCE-ONLY · NOT DEPLOYED` | No | [fineweb_322m_hf_f16.gguf](SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_f16.gguf) · [fineweb_322m_hf_q4_k_m.gguf](SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q4_k_m.gguf) · [exports/fineweb_322m_hf/](SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/) |
| **17k -> Chat SFT Smoke (Dec 7)** | `OLDER · REFERENCE-ONLY` | `latest.pt`: **YES (AdamW)** | [best.pt](SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/best.pt) · [latest.pt](SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/latest.pt) · `smoltalk+alpaca` smoke (`val_loss 2.0868`) · [run_summary.json](SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/run_summary.json) |
| **Live-Teach Checkpoints** | `OLDER · REFERENCE-ONLY` | `latest.pt`: **YES** | [best.pt](SymonTraining/learn_by_interaction/checkpoints/best.pt) · [latest.pt](SymonTraining/learn_by_interaction/checkpoints/latest.pt) |
| **TinyStories 322M (Dec 6)** | `OLDER · REFERENCE-ONLY` | `latest.pt`: **YES (AdamW)** | [best.pt](SymonTraining/learn_by_bin/tinystories_322m/checkpoints/best.pt) · [latest.pt](SymonTraining/learn_by_bin/tinystories_322m/checkpoints/latest.pt) · [run_summary.json](SymonTraining/learn_by_bin/tinystories_322m/checkpoints/run_summary.json) |
| **TinyShakespeare 10.75M** | `LEARNING TRACK · REFERENCE-ONLY` | `latest.pt`: **YES** | [best.pt](SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/best.pt) · [latest.pt](SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/latest.pt) |

### Frozen Dataset and Manifests

- **Pinned UltraChat `train_sft` Parquet Shards (`CURRENT`):** [shards/](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/) (`698.1 MiB`, 3 shards at `8049631c405ae6576f93f445c6b8166f76f5505a`).
- **Runnable In-Project Manifest (use for new offline freezes):** [shards_manifest.in-project.json](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards_manifest.in-project.json) *(verified offline to reproduce identical `train`/`val` arrays)*.
- **Historical Staging Manifests (`REFERENCE-ONLY`, preserved byte-for-byte):** [shards_manifest.json](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards_manifest.json) (`SHA-256: 1069b51c...`) · [ultrachat.sha256](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.sha256) · relocation sidecar [RELOCATED-PATHS.json](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/RELOCATED-PATHS.json).
- **Frozen 2,000-Row Tokenized Split (`CURRENT`):** [ultrachat.json](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json) (`16 MiB`, `train=1889`, `val=111`, SHA-256 `acf2ef6f...`).
- **Older Smoke Cache (`REFERENCE-ONLY`, do not use for repro runs):** [sft_cache.pt](SymonTraining/learn_by_interaction/sft_chat_322m/data/sft_cache.pt).

---

## 2. Reproducibility Provenance and What Was Actually Proved

Full evidence: [2026-12-09-sft-baseline-receipt.md](SymonTraining/docs/receipts/2026-12-09-sft-baseline-receipt.md).

- **Exact Runner Commit:** `8e9bbdea2302ce40b19a2864812a2587ea417e20` (code hashes recorded in both manifests: `repro_sft.py` `d672b6ac...`, `train_sft.py` `3fe89ede...`, `config_322m.py` `0191ba86...`, `transformer_322m.py` `32214194...`).
- **Base Checkpoint Input:** `SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt` (`SHA-256: aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a`).
- **Dataset Input:** `HuggingFaceH4/ultrachat_200k` (`train_sft`, full SHA `8049631c405ae6576f93f445c6b8166f76f5505a`, frozen split `acf2ef6ff788b7f7ed3d652288307891d9c4e2971b9b5e54c41a0c2df551998d`, `1,889` train / `111` val, zero initial prompt-group overlap).
- **Seed and Determinism Settings:** `SEED=42`, `PYTHONHASHSEED=42`, `CUBLAS_WORKSPACE_CONFIG=:4096:8`, `strict_torch_determinism=True`, `HF_HUB_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`.
- **Recorded Hardware and Software Versions:** `NVIDIA GeForce RTX 5070 Ti` (driver `615.71.10`), `Linux-7.1.13+deb14-amd64`, `Python 3.13.5`, `torch==2.15.0` (`CUDA 13.2`), `triton==3.9.0`, `numpy==2.5.5`, `tiktoken==0.14.0`, `pyarrow==26.0.1`, `datasets==5.2.0`.
- **Measured Parity (Baseline A vs. Baseline B):**
  - `best.pt` (`bfloat16`, step 100): **`267/267` tensors exact** (`373,608,448/373,608,448` elements, `max_abs_diff = 0.0`, identical file SHA-256 `212a1424...`).
  - `latest.pt` (`float32`, step 100): **`267/267` model tensors exact + `798/798` AdamW optimizer state tensors exact** (identical file SHA-256 `68e56fce...`).
  - Validation trajectory (steps 25 / 50 / 75 / 100): identical (`1.8784 -> 1.8133 -> 1.8542 -> 1.7091`, final `ppl 5.52`); `21/21` train steps and `12/12` fixed-prompt samples identical.
- **What the Two 100-Step Runs Actually Proved:** Deterministic, strictly offline, hash-verified single-host repeatability of the 36k -> Chat SFT pipeline on SYMON (`RTX 5070 Ti`, `PyTorch 2.15.0+cu132`), clean `val_loss` reduction (`1.8784 -> 1.7091`), and exact checkpoint/optimizer parity.
- **What They Did NOT Prove:** Production chat quality (step-100 sample replies are still early/noisy — 100 steps on 1,889 rows is a repeatability baseline, **not** a serving candidate), semantic deduplication or held-out benchmark generalization, cross-GPU or cross-PyTorch-version bitwise portability, or live serving/GGUF export quality.

---

## 3. Runbook A — Build and Environment Setup

### A1. Python Virtual Environment (`.venv`)
- **What / When:** Installs or repairs the single project `.venv` used by training, export, API, portal, and tests. Use on a fresh checkout or after editing [requirements.txt](requirements.txt).
- **Start in:** `cd /home/google/SymonStack`
- **Command:** `make install-deps` *(to recreate `.venv` from scratch: `python3 -m venv .venv && make install-deps`)*
- **Outputs / Success:** `.venv/bin/python` imports `torch`, `fastapi`, `flask`, `waitress`, `safetensors`, `gguf`, `pyarrow`, `tiktoken` cleanly (`0` exit code).
- **Common failure / recovery:** If `.venv` was moved and shebangs break, `source SymonTraining/learn_by_bin/env.sh && ensure_env core` auto-repairs `.venv/bin/*` shebangs.

### A2. React + Vite Web Portal Bundle (`portal/web/dist/`)
- **What / When:** Compiles [portal/web/src/](portal/web/src/) into static production assets served by [portal/flask_app.py](portal/flask_app.py). Use after any frontend change and before deploying.
- **Start in:** `cd /home/google/SymonStack`
- **Command:** `make build-web`
- **Outputs / Success:** Writes `portal/web/dist/index.html` and hashed `portal/web/dist/assets/*` (`✓ built in ...`).
- **Common failure / recovery:** Do not call broken `~/.local/bin/pnpm` directly — `make build-web` invokes `corepack pnpm@10.15.0` automatically.

### A3. Native C++ CUDA `llama-server` and `llama-quantize`
- **What / When:** Clones/builds `llama.cpp` natively for RTX 5070 Ti (`sm_120a`) via [engine/cpp/build_llama_server.sh](engine/cpp/build_llama_server.sh) ([engine/cpp/README.md](engine/cpp/README.md)). *(Not re-run during this merge pass; already built on disk.)*
- **Start in:** `cd /home/google/SymonStack`
- **Command:** `make build-cpp`
- **Outputs / Success:** Binaries at `engine/cpp/build/bin/llama-server` and `engine/cpp/build/bin/llama-quantize` (both gitignored).
- **Common failure / recovery:** If `ccache` hits permission errors inside a restricted shell, prefix with `CCACHE_DIR=/tmp/ccache make build-cpp`.

### A4. Illustrated Reference and Roadmap PDFs
- **What / When:** Rebuilds [Transformer_Visual_Reference_Guide.pdf](SymonTraining/docs/Transformer_Visual_Reference_Guide.pdf) and [LLM_Roadmap_Guide.pdf](SymonTraining/docs/LLM_Roadmap_Guide.pdf). *(Not re-run during this pass.)*
- **Start in:** `cd /home/google/SymonStack`
- **Command:** `make -C SymonTraining pdfs`
- **Outputs / Success:** Both PDFs exist with valid `%PDF-` headers (verified by `make test-training` test 10).

---

## 4. Runbook B — Run Stack, Services and Host GPU Compute Mode

### B1. Check Live Stack Health and Ports
- **What / When:** Read-only check of all 5 local ports (`:8000` Portal, `:9000` MinIO, `:9100` API, `:9200` C++, `:9300` MCP), user systemd units, and RTX 5070 Ti VRAM. Port registry: [PORTS.md](PORTS.md).
- **Start in:** `cd /home/google/SymonStack`
- **Command:** `make status` *(calls [scripts/ports.sh](scripts/ports.sh))*
- **Success:** All 5 ports show `[UP]`, `minio.service` and `symonstack.service` show `active`.
- **Common failure / recovery:** If a port is `[DOWN]`, inspect `make logs` (`journalctl --user -u symonstack.service -n 60`).

### B2. Manage Persistent Service or Foreground Stack
- **What / When:** Production runs persistently via [systemd/symonstack.service](systemd/symonstack.service) (symlinked at `~/.config/systemd/user/symonstack.service`, runtime drop-in template [react-flask.conf.template](systemd/symonstack.service.d/react-flask.conf.template)). For interactive local debugging when `symonstack.service` is stopped, use foreground mode ([scripts/start_stack.sh](scripts/start_stack.sh)).
- **Start in:** `cd /home/google/SymonStack`
- **Commands:** `make restart` · `make stop` · `make logs` · *(foreground dev only when service stopped: `make start`)*
- **Common failure / recovery:** **Never** run `make restart` while a GPU trainer is running inside `symonstack.service`'s cgroup — check `pgrep -af 'train_(bin|sft)\.py'` first, or deploy via Runbook E (`scripts/deploy-react-flask.sh` refuses unsafe restarts automatically). Individual standalone launchers live at [engine/api/run_api.sh](engine/api/run_api.sh), [engine/cpp/run_llama_server.sh](engine/cpp/run_llama_server.sh), [bridges/symon-mcp/run_mcp_http.sh](bridges/symon-mcp/run_mcp_http.sh), [bridges/symon-mcp/run_mcp_stdio.sh](bridges/symon-mcp/run_mcp_stdio.sh), and [portal/run_portal.sh](portal/run_portal.sh) (`PORTAL_LEGACY=1` forces stdlib [portal/server.py](portal/server.py)).

### B3. Host GPU Compute Mode (AMD Display vs. NVIDIA Desktop)
- **What / When:** Moves X11/Mesa onto the secondary AMD Radeon card so the RTX 5070 Ti has ~15.6+ GiB free VRAM for full-batch training (`gpu_compute_mode.sh` affects host `/etc/X11/xorg.conf.d/`). *(Only `status` tested during this pass.)*
- **Start in:** `cd /home/google/SymonStack`
- **Commands:**
  - Inspect mode (read-only): `make gpu-status`
  - Switch to AMD headless compute: `sudo bash SymonTraining/learn_by_bin/gpu_compute_mode.sh compute --restart`
  - Restore NVIDIA desktop (also TTY rollback): `sudo bash SymonTraining/learn_by_bin/gpu_compute_mode.sh normal --restart`
- **Outputs / Success:** `make gpu-status` reports `COMPUTE (AMD-only X11 + Mesa active)` and `nvidia-smi` shows `~18–284 MiB` used.
- **Common failure / recovery:** If display fails to come up on AMD, switch to a Linux TTY (`Ctrl+Alt+F3`) and run the `normal --restart` command above.

---

## 5. Runbook C — Train, Resume, Evaluate and Live-Teach Models

### C1. Start a Reproducible 36k -> Chat SFT Run from `best.pt` (Project-Local Offline Baseline & Next Bounded Candidate)
- **Simplified Training dashboard (`CURRENT`):** `/portal/advanced/` and now also `/administration/training/` (both admin-only) render the same 3-item view — **FineWeb 36k Base** (completed, with `best.pt` + receipt), **Train Symon Chat** (recommended next, 4,000 steps from the 36k base; job id `sft_chat_4000_from_36k`), **Larger Symon Base** (future, not runnable). Tiny Shakespeare / TinyStories / smoke / overnight / 2-day / long-context / sparse-MoE entries remain on disk and are tucked into the "Runbook — every job in the catalog" `<details>` collapsed by default. Backend: `GET /api/training/simplified` ([training_hook.py](engine/api/hooks/training_hook.py) `simplified_overview()`). The 4,000-step entry reuses `train_sft.py` through the existing `TrainingControlHook.start_job` single-GPU guard — no new launcher script. Preflight receipt: [2026-12-09-admin-training-preflight-receipt.md](SymonTraining/docs/receipts/2026-12-09-admin-training-preflight-receipt.md).
- **Long GPU Pipelines surfaced in Administration → Training AND Portal → Advanced (`CURRENT · LOCAL BUILD ONLY`):** Both the **2-Day Full Pipeline** (`pipeline_2day_pro`) and the **7-Hour Chat SFT** (`sft_chat_7h_from_36k`) share one server-side launcher `POST /api/training/jobs`. The pre-existing 2-day card is repaired in place (not duplicated) — its Run button now goes through `preflight_pipeline_2day` which blocks on (a) `base_ckpt_protection_missing` (run_2day_pipeline.sh has no `--outputs-root`/`--base-ckpt-dir` flag, Stages 1-2 via run_15k.sh would overwrite the pinned 36k best.pt) and (b) `export_stage_requires_separate_approval` (Stage 4 is HF+GGUF promotion, must not be hidden behind Run). Both jobs are `uses_gpu=True` and share `_active_gpu_job()` — the server rejects a cross-job Start while the other is running. Watchdog repair: `_wall_clock_watchdog` now uses a strict-status gate for SIGINT and a liveness gate for SIGTERM/SIGKILL so all three stages fire (verified end-to-end). Receipt: [2026-12-09-wire-both-jobs-receipt.md](SymonTraining/docs/receipts/2026-12-09-wire-both-jobs-receipt.md). Row floor: **≥66,400 training rows** at the ≤3-epoch item gate (6,225×32 = 199,200 items seen ÷ 3), not 20k — the earlier 20k figure in this map was wrong.
- **Train Symon Chat launcher — 7-hour wall-clock budget (`CURRENT · LOCAL BUILD ONLY`):**
  - Exact menu clicks (in either entry point): Sign in as owner/admin → **Administration → Training → Train Symon Chat** (or **Portal → Advanced → Train Symon Chat**) → *review the Launch-time Preflight card* → *review the Exact run config card* → click **Start 7-hour run** → confirm in the modal. Both paths POST the same request (`job_id=sft_chat_7h_from_36k`, `confirm_long_run=true`) to the one server-side launcher [engine/api/app.py](engine/api/app.py) `POST /api/training/jobs` — there is no second launch path.
  - **Run bound by wall-clock, not step count.** Budget: 7.0 hours. Safe-stop margin: 300 s. Watchdog: `TrainingControlHook._wall_clock_watchdog` SIGINTs at `T-5min` (train_sft.py finishes the in-flight step and flushes its last `--save-every` checkpoint), SIGTERM at `T`, SIGKILL at `T+30s`. Step cap: `MAX_STEPS_HARD_CAP = 6,225` derived from `STEPS_PER_SEC_ESTIMATE = 0.25` — bounds the trainer even if the watchdog can't fire.
  - Launch-time preflight (admin-only): `GET /api/training/preflight/sft_chat_7h` ([training_hook.py](engine/api/hooks/training_hook.py) `preflight_sft_chat_7h()`) runs 7 checks — base SHA-256 match, frozen split present + digest, **measured** item + assistant-token epoch exposure vs. a ≤3× gate (NOT a row-count threshold), fresh unseen holdout present, UltraChat provenance clearance file present with Dataset-Revision-SHA/Scope/Evidence/Signed-Off-By/Signed-Off-UTC fields that match the frozen SHA, output dir gitignored, no competing GPU job. The same preflight re-runs inside `POST /api/training/jobs` for this job id; a stale UI cannot push a run past a check that has since failed. 409 responses carry the structured verdict (`detail.error = "preflight_blocked"`, `detail.preflight`) so the Admin UI repaints Blocked from server truth.
  - **Launcher uses the same pinned manifest preflight verified.** The catalog `cmd` carries sentinels `__FROZEN_SPLIT_DIGEST__`, `__SFT_RUN_OUT_DIR__`, `__MAX_STEPS_HARD_CAP__`. At launch, `start_job` reads `ultrachat.sha256` from disk, mints a fresh timestamped `runs/repro-36k/sft-chat-7h-<ts>/` directory, injects `MAX_STEPS_HARD_CAP`, and records the resolved cmd + resolved frozen split path + measured digest on the job record for audit. Resolved cmd is `.venv/bin/python -u SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py run <frozen_split> <sha256> <base_ckpt> <ts_out_dir> --max-steps 6225`. `repro_sft.py` now accepts `--max-steps` and treats a SIGINT exit (rc 130) with at least one saved checkpoint as a clean safe-stop (not a failure).
  - **Current preflight verdict (`BLOCKED · 2 blockers`):** (1) `corpus_exposure_exceeds_epoch_gate` — measured on the current frozen split: item-level exposure = 99.6× (each row trained ≈100 times); assistant-token exposure = 105.5× (~132.6 M trained vs. 1.26 M usable) — gate ≤ 3×. (2) `provenance_review_required` — UltraChat 200k is `REVIEW REQUIRED` here (synthetic OpenAI assistant turns = external teacher), awaiting `PROVENANCE_CLEARED.md` with Dataset-Revision-SHA matching the frozen split's SHA-256. The earlier one-time UltraChat download was for baseline-a/b (100-step smoke), NOT clearance for this full run. `fresh_holdout_missing` is CLEARED — see `held_out_fresh.json` below.
  - **Fresh unseen holdout (`CURRENT`):** [held_out_fresh.json](SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/held_out_fresh.json) — 48 independently-authored prompts across greetings, instruction formatting, factual, practical, multi-turn, tool-abstain, and stop-cleanliness. SHA-256 `e690848fe35fa983d8c51fc481803750950ba3a7e2db08c9d9960d87963fb490`. Overlap check: [verify_fresh_holdout_no_overlap.py](scripts/verify_fresh_holdout_no_overlap.py) — 14 regression ids checked, 0 overlaps, 0 byte-matches in the frozen split.
  - Smallest pinned prerequisites to clear this: an enlarged `data/repro-36k/ultrachat-20k.json` (≥20k unique dialogues, 95/5 prompt-group separation, SHA-256 `.sha256` sidecar), swap `FROZEN_SPLIT_REL`/`FROZEN_SPLIT_DIGEST_REL` in `preflight_sft_chat_7h` to point at it, and a `PROVENANCE_CLEARED.md` with Dataset-Revision-SHA matching the new frozen file. Full detail: [2026-12-09-unblock-7h-chat-sft-receipt.md](SymonTraining/docs/receipts/2026-12-09-unblock-7h-chat-sft-receipt.md).
  - **Log destination:** `engine/api/data/training_logs/<run_id>.log` (gitignored). **Checkpoint destination:** `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/sft-chat-7h-<ts>/checkpoints/{best,latest}.pt` (gitignored). **Base + base SHA:** `SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt` sha256 `aa7df6d5…` (re-verified here).
  - **Live WebUI rollout (SEPARATE approval step):** the Admin → Training tab + the 7h endpoint are in local code only — not yet in the live `https://symoneural.com/administration/training/` bundle. Rolling it live requires `make build-web && bash scripts/deploy-react-flask.sh` from an approved terminal, after a clean `make test-portal` and the deploy preflight. Not triggered by this change and not by my click here.
  - **Mock-launcher regression (`CURRENT`):** [tests/test_admin_training_launcher.py](tests/test_admin_training_launcher.py) — 6 FastAPI cases cover preflight RBAC (401/403/200), blocked-preflight 409, ready-preflight launch + duplicate rejection, running→succeeded transition without smoke promotion, non-admin 403, and the `planned` card contract. Plus 10 inline server-contract assertions passed in-session covering: real preflight blocked; start_job refuses blocked; long_run guard fires first; cmd sentinels substitute with preflight-verified values; duplicate rejected by GPU lock; smoke mock exit does NOT promote the dashboard.
- **What / When:** Runs an isolated, deterministic Chat SFT initialized from the **36k base `best.pt`** (never resumes old SFT optimizer state, never ingests private data, never writes into Git-tracked paths). `repro_sft.py` now permits documented **gitignored** in-project paths (`SymonTraining/learn_by_interaction/sft_chat_322m/{data,runs}/`, verified via `git check-ignore`) so runs persist on disk instead of RAM-backed `/tmp`, while still refusing any tracked or non-gitignored path inside the repository. Full guide: [REPRO_SFT.md](SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md).
- **Start in:** `cd /home/google/SymonStack`
- **Required inputs:** Verified in-project `ultrachat.json` + digest `ultrachat.sha256` + `fineweb_322m/checkpoints/best.pt` (`aa7df6d5...`), `>= 12,000 MiB` free VRAM, clean Git status on `repro_sft.py`/`train_sft.py`/`config_322m.py`/`transformer_322m.py`.
- **Commands (project-local gitignored run directory — do NOT execute without explicit training approval):**
  ```bash
  # 1. Read-only offline verification of frozen dataset:
  read -r DIGEST _ < SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.sha256
  HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python \
    SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py verify \
    SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json "$DIGEST"

  # 2. Launch a new isolated reproducible run into documented gitignored runs/ (NOT /tmp):
  HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python \
    SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py run \
    SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json "$DIGEST" \
    SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt \
    "SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/candidate-$(date +%Y%m%d-%H%M%S)"
  ```
- **Shortest Evidence-Based Commercial Next Action (`HOLD` — evaluated read-only before scheduling any run):**
  - Read-only 3-candidate evaluation ([2026-12-09-commercial-readiness-eval.json](SymonTraining/docs/receipts/2026-12-09-commercial-readiness-eval.json)) compared the served `17k` GGUF, `36k` FineWeb base, and `repro-36k` 100-step Chat SFT Baseline A (`Baseline B` = bit-exact repeatability proof, not a second quality candidate). Native `/v1/completions` + `StreamingStopGuard` eliminated `100%` of raw `<|im_end|>` control tags across all 3 candidates (`0/18`), and Baseline A proved assistant-masked SFT teaches clean stopping on `"Hello"` (`finish=stop`, `34` tok) + multi-turn recall (`"My favorite number is 7."`), **but** 100 steps on `1,889` dialogues is still below commercial quality on factual, instruction-formatting, and Python tasks.
  - **Recommended single bounded next run (only after commercial dataset-provenance clearance):** Freeze a fixed, commercially cleared `20,000`-dialogue offline SFT manifest (`95/5` prompt-group split) under gitignored `sft_chat_322m/data/` and run one bounded `1,500`-step reproducible SFT from `fineweb_322m/checkpoints/best.pt` (`aa7df6d5...`) into `sft_chat_322m/runs/repro-36k/sft-20k-1500steps` (`micro=4`, `accum=4`, `lr=3e-5 -> 3e-6`, `ctx=1024`, `SEED=42`).
  - **Visible Commercial Chat Release Gates (manual sign-off required — deterministic training alone is NOT readiness):**
    1. **Dataset / Tokenizer / Model Provenance & Commercial-Use Clearance (`REVIEW REQUIRED`):** Base FineWeb-Edu (`ODC-By`) and GPT-2 BPE (`MIT`) are clear, **but** `HuggingFaceH4/ultrachat_200k` (MIT repo) contains synthetic OpenAI API outputs — flag and clear (or replace with a commercially cleared SFT dataset) before commercial release.
    2. **Held-Out Quality & Safety / Privacy Checks (`BLOCKING HOLD`):** Pass clean greeting stop, factual accuracy, instruction formatting, practical coding, multi-turn memory, and privacy/refusal probes with zero raw control tags.
    3. **Reproducible Checkpoints (`PASSED — BASELINE PROVED`):** Bit-exact `best.pt` + `latest.pt` parity across Baseline A & B; preserve project-local `manifest.json` + SHA-256 verification.
    4. **Candidate Export & Serving Validation (`PENDING CANDIDATE`):** Export candidate `best.pt` -> HF/GGUF, validate template + `StreamingStopGuard` (including split-chunk tags), latency, VRAM budget, crash recovery, and prior-release rollback before promotion.
- **Outputs / Success:** Writes `manifest.json` (with full dataset revision SHA) before step 1, live `training.log`, `checkpoints/{best.pt,latest.pt,run_summary.json}`, and `result.json` with `"status":"complete"`.
- **Common failure / recovery:** If `run` refuses with `Commit the runner and training modules before running`, commit edits to those 4 files first; if it refuses with an in-repo path error, target a gitignored path under `sft_chat_322m/{data,runs}/` (never tracked paths); if interrupted, inspect `result.json` and start fresh in a new run directory.

### C2. Start Full Chat SFT or Multi-Stage Pipeline from `best.pt`
- **What / When:** Runs longer assistant-masked Chat SFT (`smoke`, `full` 3,000 steps, `overnight`, or `2day` pipeline) via [sft_chat_322m/run.sh](SymonTraining/learn_by_interaction/sft_chat_322m/run.sh) and [train_sft.py](SymonTraining/learn_by_interaction/sft_chat_322m/train_sft.py). *(Not executed during this pass.)*
- **Start in:** `cd /home/google/SymonStack`
- **Canonical commands:** `make train-sft-smoke` · `make train-sft-full` · `make train-overnight` · `make train-2day` *(or via browser UI at `https://symoneural.com/symontraining/` backed by [training_hook.py](engine/api/hooks/training_hook.py))*.
- **Outputs / Success:** Checkpoints in `SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/` (`best.pt` inference weights + `latest.pt` with optimizer state + `run_summary.json`).
- **Common failure / recovery:** On OOM, ensure AMD compute mode (`make gpu-status`) and unload `engine/api` PyTorch model first (`SYMON_AUTOLOAD=0` is already default in `react-flask.conf`).

### C3. Resume Interrupted Pretraining or SFT from `latest.pt` (Optimizer State)
- **What / When:** Continues an interrupted run using **both model weights and AdamW optimizer state** stored in `latest.pt` (never `best.pt`).
- **Start in:** `cd /home/google/SymonStack`
- **Commands:**
  - Pretraining resume ([train_bin.py](SymonTraining/learn_by_bin/train_bin.py), VRAM presets in [fineweb_322m/README.md](SymonTraining/learn_by_bin/fineweb_322m/README.md)): `bash SymonTraining/learn_by_bin/fineweb_322m/run_15k.sh` *(passes `--resume`, reads `fineweb_322m/checkpoints/latest.pt`, falls back automatically to `latest.pt.prev` if corrupted, fails closed rather than silently starting fresh, and exits `130` cleanly on `Ctrl+C` without writing partial optimizer state)*.
  - SFT resume: `.venv/bin/python SymonTraining/learn_by_interaction/sft_chat_322m/train_sft.py --resume ...`
- **Outputs / Success:** Resumes at `step = ckpt["step"] + 1` with restored learning rate, optimizer moments, and RNG state; logs to `fineweb_322m/runs/fineweb_322m.log`.
- **Common failure / recovery:** If `--resume` raises `no valid checkpoint found`, restore `latest.pt` from MinIO (`make sync-pull`) rather than omitting `--resume`.

### C4. Evaluate or Sample Read-Only from `best.pt`
- **What / When:** Inspects recorded eval metrics or generates text completions from inference weights (`best.pt`) without altering any checkpoint or optimizer state. *(Interactive GPU sampling was not re-run during this merge pass; read-only metric inspection was verified.)*
- **Start in:** `cd /home/google/SymonStack`
- **Commands:**
  - Read-only inspect recorded Baseline A eval loss and fixed-prompt samples: `cat SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/result.json && grep -E '\[EVAL|\[SAMPLE\]' SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/training.log`
  - Interactive sample from Baseline A `best.pt`: `.venv/bin/python SymonTraining/learn_by_bin/sample_bin.py --checkpoint SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt` *(calls [sample_bin.py](SymonTraining/learn_by_bin/sample_bin.py))*
  - Interactive sample from 36k FineWeb base `best.pt`: `bash SymonTraining/learn_by_bin/fineweb_322m/sample.sh`
  - TinyStories / TinyShakespeare samples: [tinystories_322m/sample.sh](SymonTraining/learn_by_bin/tinystories_322m/sample.sh) · [tiny_shakespeare/sample.sh](SymonTraining/learn_by_docs/tiny_shakespeare/sample.sh)
  - Interactive live teaching (optional micro-updates): `make -C SymonTraining live-teach` ([run_live_teach.sh](SymonTraining/learn_by_interaction/run_live_teach.sh) · [live_teach.py](SymonTraining/learn_by_interaction/live_teach.py) · [modalities/README.md](SymonTraining/learn_by_interaction/modalities/README.md))
- **Success:** Prints eval metrics or sampled completions using ~0.65 GB VRAM and leaves all `.pt` hashes unchanged.

### C5. Shard Prep, TensorBoard and Planned Tracks
- **Prepare `.bin` shards:** [prepare_shards.py](SymonTraining/learn_by_bin/prepare_shards.py) · [learn_by_bin/README.md](SymonTraining/learn_by_bin/README.md)
- **TensorBoard:** `make -C SymonTraining tensorboard`
- **Planned tracks (`PLANNED`):** [ROADMAP_CHECKLIST.md](SymonTraining/docs/ROADMAP_CHECKLIST.md) · [long_context_322m](SymonTraining/learn_by_bin/long_context_322m/checklist.md) · [moe_sparse_600m](SymonTraining/learn_by_bin/moe_sparse_600m/checklist.md) · [code_lora_322m](SymonTraining/learn_by_code/code_lora_322m/checklist.md) · [reasoning_grpo_322m](SymonTraining/learn_by_code/reasoning_grpo_322m/checklist.md) · [custom_docs_lora](SymonTraining/learn_by_docs/custom_docs_lora/checklist.md) · [synthetic_textbooks](SymonTraining/learn_by_docs/synthetic_textbooks/checklist.md) · [dpo_align_322m](SymonTraining/learn_by_interaction/dpo_align_322m/checklist.md).

---

## 6. Runbook D — Export and Quantize Models (HF and GGUF)

- **What / When:** Converts a Symon `best.pt` into HuggingFace (`Qwen3ForCausalLM` tensor layout — 100% Symon scratch weights) + GGUF (`F16`, `Q8_0`, `Q4_K_M`) for `llama-server`. *(Not executed during this pass; existing exports in [exports/](SymonTraining/deploy/quant_serve_322m/exports/) are from the Dec 7 17k base.)*
- **Start in:** `cd /home/google/SymonStack`
- **Command:** `make export-gguf` *(runs [SymonTraining/deploy/quant_serve_322m/run.sh](SymonTraining/deploy/quant_serve_322m/run.sh) -> [run_export.sh](SymonTraining/deploy/run_export.sh) -> [export_hf_and_gguf.py](SymonTraining/deploy/export_hf_and_gguf.py))*
- **Outputs / Success:** Writes `model.safetensors`, `config.json`, `tokenizer.json`, and `*.gguf` under `SymonTraining/deploy/quant_serve_322m/exports/`.
- **Common failure / recovery:** If GGUF conversion reports missing `llama-quantize`, run `make build-cpp` (Runbook A3) first. To serve a `.pt` standalone without `engine/api`, run `bash SymonTraining/deploy/quant_serve_322m/run.sh serve` ([serve_api.py](SymonTraining/deploy/serve_api.py)).

---

## 7. Runbook E — Deploy, Update and Rollback Web and API

- **What / When:** Safely deploys built React UI (`portal/web/dist/`) + Flask/API/template changes into live `/home/google/SymonStack` and restarts `symonstack.service` **only** when zero trainers share the web service cgroup. Covers all changed templates (`portal/index.html`, `portal/css/symon.css`, `portal/js/app.js`, fallback HTMLs), backend files (`portal/flask_app.py`, `engine/api/app.py`, `engine/api/hooks/{auth,billing,chat_guard,connector,cpp,model}_hook.py`), `portal/run_portal.sh` (`.venv`-aware), `portal/web/src/`, and `portal/web/dist/`. *(Stopped before live deploy/restart of the connector-grounding & anti-hallucination update until explicitly approved.)*
- **Start in:** `cd /home/google/SymonStack`
- **Commands (single-checkout in-place deploy when `WT == LIVE` with true active-prior-release rollback):**
  1. **Capture true active prior release BEFORE rebuilding `portal/web/dist/`** (extracts the live running commit's templates, backend files, launcher, and `portal/web/src` from Git + copies live `portal/web/dist/` verbatim + records newer files like `chat_guard.py` in `.files-absent-in-prior` so rollback restores the actual running release rather than already-edited working files):
     ```bash
     PRIOR_COMMIT=a555348bd11716771c47f314e23bf85db403e62b \
       bash scripts/snapshot-prior-release.sh .deploy-backup/prior-active-a555348
     ```
  2. Build fresh bundle: `make build-web`
  3. Dry-run preflight (writes nothing, restarts nothing): `bash scripts/deploy-react-flask.sh --dry-run`
  4. Full trainer-safe deploy (coordinated frontend + backend activation): `PRIOR_COMMIT=a555348bd11716771c47f314e23bf85db403e62b bash scripts/deploy-react-flask.sh` *(uses [scripts/lib/preflight.sh](scripts/lib/preflight.sh); detects `WT == LIVE` to skip self-copy/`rm -rf` and preserve `.venv`-aware `portal/run_portal.sh`; refuses stale `dist/` [exit 13/14] or in-cgroup trainer [exit 10]; verifies `/health`, `0` guest routes, `401` on anonymous `POST /v1/chat/completions`, `301` on `/design-preview` & `/design-preview/`, `200` on `/`, `/architecture/`, `/gallery/`, `/pricing/`, `/symonchat/`, `/administration/`, and `401` on unauthenticated `/api/admin/minio/checkpoints` and `/api/admin/readiness`)*
  5. **Rollback to the exact active prior release if needed** (verified non-mutating `--dry-run` first, then live restore + restart):
     ```bash
     BACKUP=/home/google/SymonStack/.deploy-backup/prior-active-a555348 bash scripts/rollback-react-flask.sh --dry-run
     BACKUP=/home/google/SymonStack/.deploy-backup/prior-active-a555348 bash scripts/rollback-react-flask.sh
     ```
- **Outputs / Success:** Prints backup directory path, `flask_app imports OK`, `symonstack.service` healthy on `:8000`/`:9100`, `0` guest routes, anonymous chat `401`, `/design-preview` `301 -> /`, canonical routes `200`, and `/api/admin/{minio/checkpoints,readiness}` `401`.
- **Common failure / recovery:** Exit `10` means a trainer is inside `symonstack.service`'s cgroup or `pgrep` failed — wait for training to finish or detach the trainer before retrying. Exit `14` means `portal/web/src` is newer than `dist/` — run `make build-web`. Always keep `.deploy-backup/prior-active-a555348` intact until the new deployment is verified on real iPhone Safari.

---

## 8. Runbook F — MinIO S3 Artifact Sync

- **What / When:** Keeps large gitignored working artifacts (`*.pt`, `*.bin`, `*.safetensors`, `*.gguf` under `SymonTraining/`) backed up in self-hosted MinIO S3 (`local/symon-model-training` on `http://127.0.0.1:9000`, Console `:9001`; [engine/storage/README.md](engine/storage/README.md)).
- **Working Checkpoints vs. MinIO Backing Data (CRITICAL):**
  - **Working project files (edit/train/export here):** `SymonTraining/` (`*.pt`, `*.bin`, `*.safetensors`, `*.gguf`).
  - **Live MinIO backing store (NEVER edit, copy, or delete backing files directly — use `mc` / `sync_artifacts.sh` over S3):** `/home/google/SymonStack/engine/storage/minio-data` (real directory, gitignored via `/engine/storage/minio-data/` in [.gitignore](.gitignore), served by `~/.config/systemd/user/minio.service`, credentials in `~/.config/minio/env` `chmod 600`).
  - **Temporary rollback copy (do not write to; pending explicit cleanup approval):** `/home/google/minio-data` (unit backup at `~/.config/systemd/user/minio.service.pre-move-20261209.bak`). Relocation & 20/20 S3 SHA-256 verification receipt: [2026-12-09-minio-storage-relocation.md](SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md).
  - **Same-disk note:** `SymonTraining/`, `engine/storage/minio-data/`, and temporary `/home/google/minio-data` all live on the **same disk** (`/dev/nvme0n1p3`, `ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`) — they are **not** independent backups against drive failure.
- **Start in:** `cd /home/google/SymonStack`
- **Commands:**
  - Verify live MinIO root, filesystem, and artifact size parity (read-only):
    ```bash
    systemctl --user show minio.service -p ActiveState -p MainPID -p FragmentPath -p ExecStart
    /home/google/go/bin/mc admin info local --json | python3 -c 'import json,sys; d=json.load(sys.stdin)["info"]; print("mode="+d["mode"], "buckets="+str(d["buckets"]["count"]), "objects="+str(d["objects"]["count"]), "drives="+str([dr["endpoint"] for s in d["servers"] for dr in s["drives"]]))'
    findmnt -no TARGET,SOURCE,FSTYPE,UUID -T /home/google/SymonStack/engine/storage/minio-data
    make sync-verify
    ```
  - Push new artifacts (conflict-safe, checks content SHA-256): `make sync-push` *(calls [SymonTraining/sync_artifacts.sh](SymonTraining/sync_artifacts.sh); uploads with `--checksum SHA256`; refuses to overwrite differing remote bytes)*
  - Intentionally overwrite updated checkpoints (e.g. after a new training run): `FORCE=1 bash SymonTraining/sync_artifacts.sh push`
  - Restore missing artifacts: `make sync-pull`
- **Success:** `ActiveState=active`, `drives=['/home/google/SymonStack/engine/storage/minio-data']`, and `make sync-verify` reports `Verified: N/N matched (... GiB total), 0 failed.` *(Note: `make sync-verify` compares byte sizes via `mc stat`; use `mc cat ... | sha256sum` or [2026-12-09-minio-storage-relocation.md](SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md) for full S3 SHA-256 verification.)*
- **Rollback of MinIO storage path (only if zero new writes landed after cutover):** Check `/home/google/go/bin/mc ls --recursive --json local/symon-model-training` first (if new writes exist, preserve both stores rather than rolling back over them); otherwise stop `minio.service`, copy `~/.config/systemd/user/minio.service.pre-move-20261209.bak` back over `~/.config/systemd/user/minio.service`, run `systemctl --user daemon-reload && systemctl --user start minio.service`, and verify via `mc admin info local`.
- **Common failure / recovery:** Exit `7` with `[CONFLICT]` means local and remote bytes differ (even if byte sizes match!) — confirm which side is newer before running with `FORCE=1`. If MinIO is unreachable, check `systemctl --user status minio.service`.

---

## 9. Runbook G — Auth, Administration, Site Navigation and Stripe Billing

- **What / When:** Sets/resets owner/admin passwords, manages users/routes/tokens at `https://symoneural.com/administration/`, provisions Stripe Sandbox/Live packs, or maintains the canonical site route & permission map. *(Credentials are NEVER stored in Git.)*
- **Start in:** `cd /home/google/SymonStack`
- **Commands:**
  - Set owner/admin password or generate one-time invite: `make set-password` ([engine/api/set_password.sh](engine/api/set_password.sh) · [set_password.py](engine/api/set_password.py))
  - Provision Stripe Sandbox products/prices: `make stripe-setup` ([engine/api/stripe_setup.sh](engine/api/stripe_setup.sh) · [billing_hook.py](engine/api/hooks/billing_hook.py)) *(Not re-run during this pass.)*
- **Protected host secret locations (outside Git, `chmod 600`):**
  - Stripe runtime config: `~/.config/symon/stripe.env` (keys: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_STARTER`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_POWER`; loaded by [systemd/symonstack.service](systemd/symonstack.service) and [billing_hook.py](engine/api/hooks/billing_hook.py)). Verify presence safely without printing values: `test -r ~/.config/symon/stripe.env && stat -c '%a %s' ~/.config/symon/stripe.env`.
  - MinIO credentials: `~/.config/minio/env` (used by `minio.service`). Verify presence: `test -r ~/.config/minio/env && stat -c '%a' ~/.config/minio/env`.
- **Common failure / recovery:** If Stripe checkout returns `400` tax-code error under Managed Payments, confirm each Stripe product has `tax_code=txcd_10105001`. Webhook signature failures return `401` by design ([auth_hook.py](engine/api/hooks/auth_hook.py), [engine/api/app.py](engine/api/app.py)).

### Site Navigation and Page-and-Permission Map

Every active page shares the finished Apple-dark shell ([AppShell.jsx](portal/web/src/components/AppShell.jsx)), shared drawer ([SiteDrawerNav.jsx](portal/web/src/components/SiteDrawerNav.jsx)), and bottom tab bar driven by [destinations.js](portal/web/src/nav/destinations.js). Drawer visibility is UX-only; real authorization is enforced server-side in [portal/flask_app.py](portal/flask_app.py) (`PROTECTED_MOUNTS` -> `GET /api/auth/check`), [auth_hook.py](engine/api/hooks/auth_hook.py) (`ADMIN_ONLY_SLUGS`), and [engine/api/app.py](engine/api/app.py).

| Canonical Path | Menu Path (Drawer / Tabs) | Page / Surface | Allowed Roles | Server Enforcement | Legacy `301` Aliases |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/` | **Explore → Overview** (Bottom: **Home**) | Tightened Homepage with single primary **Chat with Symon** CTA (`#btn-home-chat-symon`) | Public | Public `200` | `/overview`, `/home`, `/design-preview`, `/design-preview/` |
| `/architecture/` | **Explore → Architecture** (Bottom: **Stack**) | Architecture & dedicated-hardware stack overview | Public | Public `200` | `/stack` |
| `/gallery/` | **Explore → Gallery** (Bottom: **Gallery**) | Dedicated Product Gallery ([GalleryPage.jsx](portal/web/src/pages/GalleryPage.jsx)); approved visuals live under `portal/web/public/gallery/` (retired Design Preview showcase excluded) | Public | Public `200` | — |
| `/pricing/` | **Explore → Pricing** (Bottom: **Pricing**) | Prepaid Token Pack Pricing | Public | Public `200` | — |
| `/symonchat/` | **Apps → SymonChat** (Bottom: **Chat**) | Signed-out sign-in/create-account gate (`#sc-auth-view`) -> signed-in streaming chat, history, plugins, Stripe top-ups ([SymonChatPage.jsx](portal/web/src/pages/SymonChatPage.jsx)) | Signed-out gate public; generation requires authenticated account | Unauthenticated `POST /v1/chat/completions` returns `401`; guest endpoints removed (`404`); `/api/billing/*` enforces session/wallet | `/chat` |
| `/learn/` | **Apps → Learn** | Live Teaching Studio ([LearnPage.jsx](portal/web/src/pages/LearnPage.jsx); interactive human corrections, distinct from batch GPU Training) | `owner`, `admin` | Flask `302 /administration/?next=...` (`401`) or `403` (wrong role); `POST /api/teach` & `GET /api/memory` admin-only | `/teach` |
| `/portal/` (tabs: `system/`, `advanced/`, `mcp/`) | **Apps → Portal** (Top & Bottom tabs: **Readiness · System · Advanced · MCP**) | Unified Apple-dark Control Portal ([PortalPage.jsx](portal/web/src/pages/PortalPage.jsx)): default **Commercial Readiness** workflow + live System telemetry + admin-only **Advanced** batch jobs + MCP Bridge | `owner`, `admin` | Flask `302` (`401`) / `403` (wrong role); `/api/admin/readiness`, `/api/training/*`, `/api/models/*` admin-only | — |
| `/symontraining/` | **Apps → Training** | Batch Training entry routed into the unified Portal **Commercial Readiness** / **Advanced** workflow (replaces overlapping mobile tabs; legacy [portal/index.html](portal/index.html) retained on disk for fallback) | `owner`, `admin` | Flask `302` (`401`) / `403` (wrong role); `/api/training/*` admin-only | `/training` |
| `/administration/` (tabs: `settings/`, `users/`, `billing/`, `routes/`, `sessions/`) | **Apps → Administration** (Top & Bottom tabs: **Settings · Users · Billing · Routes · Sessions · MinIO**) | Administration Dashboard + Sign-in / Invite Setup (`?setup=`) & `?next=` return ([AdministrationPage.jsx](portal/web/src/pages/AdministrationPage.jsx)); **Settings** tab holds the server-authoritative Customer Chat on/off switch with confirmation modal + audit history | Sign-in gate public; dashboard & `/api/admin/*` `owner`/`admin` only | Bare `/administration/` renders sign-in (or defaults to Settings tab for signed-in admin); sub-tabs enforce Flask `302`/`403` + API `401`/`403` | `/admin` |
| `/administration/minio/` | **Apps → Administration → MinIO** (or Admin **MinIO** tab) | MinIO Read-Only Checkpoint Browser (same-origin via `GET /api/admin/minio/checkpoints`; zero raw console/S3/loopback/private-path exposure) | `owner`, `admin` | Flask `302` (`401`) / `403` (wrong role); `require_logged_in_admin` on API | `/minio`, `/checkpoints` |
| Custom DB routes (e.g. `/<slug>/`) | **My Access → `<label>`** | Member-granted routes from `user.accessible_routes` | Explicitly granted `member`/`customer` + `admin` | `/api/auth/check` DB route grant | — |
| Unknown paths | — | Honest `404 — Page Not Found` ([NotFoundPage.jsx](portal/web/src/pages/NotFoundPage.jsx)) | Public | HTTP `404` (no silent homepage fallback) | — |

- **What was removed vs. moved to Advanced:**
  - **Removed completely:** Standalone **Design Preview** page (`DesignPreviewPage.jsx`, `Tools` drawer section; `/design-preview` & `/design-preview/` now `301` → `/`); **3-message guest trial** (all client quota UI/copy and server routes `GET /api/chat/guest-status`, `POST /api/chat/guest` deleted; anonymous `POST /v1/chat/completions` returns `401` unconditionally); duplicate homepage cards/CTAs and overlapping legacy mobile Portal tab bar.
  - **Moved to admin-only Portal → Advanced (`/portal/advanced/`):** Research/batch GPU runners, verification scripts, MinIO sync triggers, and short/overnight/2-day training launchers — keeping all underlying scripts, checkpoints, CLI access, single-GPU guards, and SIGINT recovery intact. The 7 planned roadmap tracks render explicitly as `PLANNED · NOT RUNNABLE` with zero Run buttons.
- **Customer Chat on/off switch (server-authoritative; `CURRENT`):** Administration → **Settings** tab holds a labeled Customer Chat toggle ([AdministrationPage.jsx](portal/web/src/pages/AdministrationPage.jsx)) with an explicit-confirmation modal and a short recent-changes audit list. State lives in the `settings` sqlite table ([auth_hook.py](engine/api/hooks/auth_hook.py) `SETTING_CUSTOMER_CHAT_ENABLED`, default `"1"`), every change writes a `settings_audit` row (old/new/by/when/note), and RBAC is enforced by `require_logged_in_admin` on `GET /api/admin/settings` and `PUT /api/admin/settings/customer_chat_enabled`. When OFF, `POST /v1/chat/completions` returns `503` with "Chat is temporarily unavailable" BEFORE any inference, tool dispatch, or token debit — so wallets stay untouched and no `chat_usage` ledger entry is written; the public `GET /api/chat/status` endpoint and `/api/auth/status.customer_chat_status` block tell the chat UI to show a warn-tone banner and disable the composer. Owners/admins and valid admin Bearer tokens continue to bypass the switch for team quality probes. Already-accepted streams finish normally. Regression: [tests/test_customer_chat_switch.py](tests/test_customer_chat_switch.py) (6 cases: default ON advertisement, customer 403, admin audit round-trip, zero-debit refusal, admin bypass, re-enable meters once).
- **Chat stop guard, connector grounding & release hold (`HOLD`):**
  - **Clean turn stopping & anti-hallucination ([chat_guard.py](engine/api/hooks/chat_guard.py), [cpp_hook.py](engine/api/hooks/cpp_hook.py), [model_hook.py](engine/api/hooks/model_hook.py)):** C++ serving routes through `/v1/completions` with native `User: / Assistant:` formatting, explicit stop sequences (`\nUser:`, `\n- User:`, `\nHuman:`, `\nSystem:`, `\nAssistant:`, `\nAssist:`, `\nBot:`, `\nAI:`, `\nQ:`, `\nA:`, `<|endoftext|>`, `<|im_end|>`, `<|im_start|>`), `repeat_penalty=1.15`, and chunk-boundary `StreamingStopGuard` blocking split control tags, role-echo, invented transcript speakers (e.g. `\nKalshi:`, `\nMachine:`), and unverified web-search/MCP claims in free-text model prose.
  - **Server-side session-scoped connectors ([connector_hook.py](engine/api/hooks/connector_hook.py), `GET /api/chat/connectors`):** Connector visibility (`not_configured`, `needs_sign_in`, `unavailable`, `connected`) comes strictly from server session state upstream of LLM generation — NEVER from model prose, browser-saved [PluginPickerDialog.jsx](portal/web/src/components/PluginPickerDialog.jsx) bookmarks, or another assistant's connectors. In this build, `kalshi_mcp` is honestly reported as `not_configured` (no external bridge or outbound call enabled; `https://api.elections.kalshi.com/mcp` listed as reference metadata only), real portfolios/trading are always blocked, and SymonChat only renders tool attribution chips (`[data-tool-execution-id]`) when a verified server `tool_executions` record exists.
  - **Held-out model verdict (`HOLD` — no candidate passes):** Expanded two-turn trace and 14-task read-only evaluation ([2026-12-09-commercial-readiness-eval.json](SymonTraining/docs/receipts/2026-12-09-commercial-readiness-eval.json)) show **none** of the 3 existing candidates (served `17k` GGUF, `36k` FineWeb base, or 100-step SFT Baseline A in its exact `<|endoftext|>` format) answers unseen greetings, two-turn follow-ups, factual/coding prompts, or raw tool questions reliably. Commercial Chat promotion remains on **HOLD** (see Runbook C1 and [2026-12-09-chat-connector-grounding-receipt.md](SymonTraining/docs/receipts/2026-12-09-chat-connector-grounding-receipt.md)).
- **Non-page / internal endpoints (kept out of browser navigation):** Raw JSON/SSE/MCP APIs (`/api/*`, `/v1/*`, `/mcp/*`, `/health`), external Caddy docs proxy (`/docs*`, `/openapi.json*`, `/symon_links/*` -> `127.0.0.1:65080`), and loopback-only daemons (`:9000` MinIO S3, `:9001` MinIO Console, `:9100` FastAPI, `:9200` `llama-server`, `:9300` MCP HTTP).

---

## 10. Runbook H — Automated Tests and Verification

- **Start in:** `cd /home/google/SymonStack`
- **Canonical Commands (single entry per suite):**
  - **All 4 suites together:** `make test`
  - **CPU-only security, billing, chat-stop/no-guest, connector grounding, navigation, Portal readiness, MinIO browser, recovery and repro-SFT suite (78 tests, zero GPU):** `CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v` ([tests/](tests/)) — includes [test_connector_grounding_and_chat_guard.py](tests/test_connector_grounding_and_chat_guard.py) covering all 4 read-only connector states (`not_configured`, `needs_sign_in`, `unavailable`, `connected` + allowlisted `get_exchange_status`), session isolation, portfolio/trade refusal, invented-speaker/role-echo/unverified-search guards, plus [test_site_navigation_and_minio.py](tests/test_site_navigation_and_minio.py) test 3 verifying the signed-in `Hello -> Kalshi MCP -> follow-up` browser flow and connected-fixture attribution.
  - **Site navigation, no-anonymous-chat, Portal Readiness/Advanced, server auth & MinIO browser suite (reproducible standalone, builds Vite into a temp dir without touching live `portal/web/dist/`; set `SYMON_CAPTURE_SCREENSHOTS_DIR=<dir>` to capture PNGs):** `CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python -m unittest tests/test_site_navigation_and_minio.py -v` ([test_site_navigation_and_minio.py](tests/test_site_navigation_and_minio.py)) — exercises Flask routes/aliases/`301` `/design-preview`/`200` `/gallery/`/`404`/`302`/`403`, `GET /api/admin/minio/checkpoints` & `GET /api/admin/readiness` anti-leakage/auth, plus Linux Headless Chromium CDP journeys across Signed-Out Visitor (`/` **Chat with Symon** → `/symonchat/` sign-in card with zero composer & `401`/`404` anonymous refusal), Customer (metered stream + `402` + admin denial), Member (custom route grant), and Owner/Admin (Learn, Portal Commercial Readiness + Advanced planned non-runnable tracks, Admin tabs + Back/Forward/Reload + MinIO search, expired `?next=` return) at `320x568`, `390x844` (mobile emulation), and `1280x900` (desktop). *(Real iOS Safari is not available on Debian Linux; verify on an iPhone after an approved deploy.)*
  - **Disposable deploy/rollback preflight suite (23 tests, zero live changes — includes T18 same-tree in-place deploy safety, T19 full templates/backend/`src`/`dist` rollback round-trip, and T20 true active-prior-release snapshot + non-mutating `--dry-run` + rollback):** `make test-preflight` ([scripts/test-preflight.sh](scripts/test-preflight.sh))
  - **7-part live stack E2E suite (spins up temp API/MCP/Portal servers):** `make test-stack` ([tests/verify_stack.py](tests/verify_stack.py))
  - **10-part SymonTraining standalone/CUDA/PDF suite:** `make test-training` ([SymonTraining/test_all.py](SymonTraining/test_all.py))
  - **Graphite browser & stubbed 402 wallet check:** `bash tests/run_graphite_checks.sh` ([test_graphite_browser_checks.py](tests/test_graphite_browser_checks.py))
- **Success:** Every suite exits `0` with `OK` / `ALL ... PASSED` / `0 fail`.

---

## 11. Receipts, Machine-Specific Dependencies and Full Inventory

- **Sanitized Receipts (`CURRENT`):**
  - Chat Connector Grounding, Anti-Hallucination & Two-Turn Model Eval Receipt: [2026-12-09-chat-connector-grounding-receipt.md](SymonTraining/docs/receipts/2026-12-09-chat-connector-grounding-receipt.md)
  - Design-Live Unification, `"Hello"` Tag Fix, Commercial Readiness Eval & Rollback Receipt: [2026-12-09-design-live-readiness-receipt.md](SymonTraining/docs/receipts/2026-12-09-design-live-readiness-receipt.md) · [2026-12-09-commercial-readiness-eval.json](SymonTraining/docs/receipts/2026-12-09-commercial-readiness-eval.json)
  - Checkpoint Backup & Conflict-Safe S3 Receipt: [2026-12-09-checkpoint-backup-receipt.md](SymonTraining/docs/receipts/2026-12-09-checkpoint-backup-receipt.md)
  - MinIO Storage Relocation and 20/20 S3 SHA-256 Receipt: [2026-12-09-minio-storage-relocation.md](SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md)
  - Paired 36k -> Chat SFT Baseline Receipt: [2026-12-09-sft-baseline-receipt.md](SymonTraining/docs/receipts/2026-12-09-sft-baseline-receipt.md)
  - Layout Consolidation Receipt and Exceptions: [2026-12-09-layout-consolidation.md](SymonTraining/docs/receipts/2026-12-09-layout-consolidation.md)
  - Local Reconciliation Log and CPU Test Receipt: [2026-12-08-reconciliation.md](SymonTraining/docs/receipts/2026-12-08-reconciliation.md) · [2026-12-08-test-receipt.md](SymonTraining/docs/receipts/2026-12-08-test-receipt.md)
- **Full Per-Category Physical File Inventory:** [SymonTraining/docs/FILE-INVENTORY.md](SymonTraining/docs/FILE-INVENTORY.md)
- **Reference Docs and Theory (`REFERENCE-ONLY`):** [README.md](README.md) · [PORTS.md](PORTS.md) · [SymonTraining/docs/HANDOFF.md](SymonTraining/docs/HANDOFF.md) · [PROJECT_ASSESSMENT.md](SymonTraining/docs/PROJECT_ASSESSMENT.md) · [theory.md](SymonTraining/docs/theory.md) · [evidence.md](SymonTraining/docs/evidence.md) · [create.md](SymonTraining/docs/create.md)
- **Machine-Specific Host Dependencies (outside Git checkout):**
  - Systemd units (`~/.config/systemd/user/symonstack.service` -> `systemd/symonstack.service`, `~/.config/systemd/user/symonstack.service.d/react-flask.conf`, `~/.config/systemd/user/minio.service` + rollback backup `minio.service.pre-move-20261209.bak`) — verify with `systemctl --user is-active symonstack.service minio.service`.
  - Reverse proxy (`/etc/caddy/Caddyfile`, reference in [portal/caddy_symontraining.caddy](portal/caddy_symontraining.caddy)) — verify with `systemctl is-active caddy`.
  - Temporary MinIO rollback folder (`/home/google/minio-data`, rollback only; active store is now in-project at `engine/storage/minio-data/`, gitignored), HuggingFace cache (`~/.cache/huggingface`), protected credential files (`~/.config/symon/stripe.env`, `~/.config/minio/env`).
  - Third-party C++ build clone (`engine/cpp/src/llama.cpp`, gitignored; rebuilt anytime via `make build-cpp`).
  - Git provenance: single canonical checkout `/home/google/SymonStack` on branch `main`; integration branch ref `reconcile/2026-12-08-integration` is preserved inside `.git` with no separate sibling worktree remaining.
