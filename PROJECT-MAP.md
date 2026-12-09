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
| **Stack Launchers and Units** | `CURRENT` | [scripts/start_stack.sh](scripts/start_stack.sh) · [scripts/ports.sh](scripts/ports.sh) · [scripts/deploy-react-flask.sh](scripts/deploy-react-flask.sh) · [scripts/rollback-react-flask.sh](scripts/rollback-react-flask.sh) · [scripts/lib/preflight.sh](scripts/lib/preflight.sh) · [systemd/symonstack.service](systemd/symonstack.service) |
| **Engine (`:9100`, `:9200`, `:9000`)** | `CURRENTLY SERVED` | [engine/api/app.py](engine/api/app.py) · [engine/api/run_api.sh](engine/api/run_api.sh) · [engine/cpp/build_llama_server.sh](engine/cpp/build_llama_server.sh) · [engine/cpp/run_llama_server.sh](engine/cpp/run_llama_server.sh) · [engine/storage/README.md](engine/storage/README.md) |
| **MCP Bridge (`:9300`)** | `CURRENTLY SERVED` | [bridges/symon-mcp/http_server.py](bridges/symon-mcp/http_server.py) · [bridges/symon-mcp/tools.py](bridges/symon-mcp/tools.py) · [bridges/symon-mcp/run_mcp_http.sh](bridges/symon-mcp/run_mcp_http.sh) · [bridges/symon-mcp/run_mcp_stdio.sh](bridges/symon-mcp/run_mcp_stdio.sh) |
| **Web Portal (`:8000`)** | `CURRENTLY SERVED` | [portal/flask_app.py](portal/flask_app.py) · [portal/run_portal.sh](portal/run_portal.sh) · [destinations.js](portal/web/src/nav/destinations.js) · [SiteDrawerNav.jsx](portal/web/src/components/SiteDrawerNav.jsx) · [portal/web/src/](portal/web/src/) · [portal/index.html](portal/index.html) · [portal/server.py](portal/server.py) |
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

### C1. Start a Reproducible 36k -> Chat SFT Run from `best.pt` (Offline Baseline)
- **What / When:** Runs an isolated, deterministic 100-step Chat SFT initialized from the **36k base `best.pt`** (never resumes old SFT optimizer state, never ingests private data, never writes into Git). Full guide: [REPRO_SFT.md](SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md).
- **Start in:** `cd /home/google/SymonStack`
- **Required inputs:** Verified in-project `ultrachat.json` + digest `ultrachat.sha256` + `fineweb_322m/checkpoints/best.pt` (`aa7df6d5...`), `>= 12,000 MiB` free VRAM, clean Git status on `repro_sft.py`/`train_sft.py`/`config_322m.py`/`transformer_322m.py`.
- **Commands:**
  ```bash
  # 1. Read-only offline verification of frozen dataset:
  read -r DIGEST _ < SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.sha256
  HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python \
    SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py verify \
    SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json "$DIGEST"

  # 2. Launch a new isolated 100-step run into a fresh directory outside the checkout (do NOT run unless training):
  HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python \
    SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py run \
    SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json "$DIGEST" \
    SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt \
    "/tmp/symon-repro-$(date +%Y%m%d-%H%M%S)"
  ```
- **Outputs / Success:** Writes `manifest.json` before step 1, live `training.log`, `checkpoints/{best.pt,latest.pt,run_summary.json}`, and `result.json` with `"status":"complete"` and `"final_step":100`.
- **Common failure / recovery:** If `run` refuses with `Commit the runner and training modules before running`, commit edits to those 4 files first; if it refuses with digest mismatch, re-verify `best.pt` and `ultrachat.json` SHA-256; if interrupted, `result.json` shows `"status":"failed"` (or is absent) — delete the incomplete scratch dir and start fresh.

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

- **What / When:** Safely deploys built React UI (`portal/web/dist/`) + Flask/API/template changes into live `/home/google/SymonStack` and restarts `symonstack.service` **only** when zero trainers share the web service cgroup. Covers all changed templates (`portal/index.html`, `portal/css/symon.css`, `portal/js/app.js`, fallback HTMLs), backend files (`portal/flask_app.py`, `engine/api/app.py`, `engine/api/hooks/{auth,billing,cpp}_hook.py`), `portal/run_portal.sh` (`.venv`-aware), `portal/web/src/`, and `portal/web/dist/`. *(Only `--dry-run` and disposable preflight tests were executed during this pass; no live deploy/restart performed.)*
- **Start in:** `cd /home/google/SymonStack`
- **Commands (single-checkout in-place deploy when `WT == LIVE`):**
  1. *(Recommended before rebuilding in-place)* Snapshot the currently-served `portal/web/dist/` before overwriting it: `cp -a portal/web/dist ".deploy-backup/pre-build-dist-$(date -u +%Y%m%dT%H%M%SZ)"`
  2. Build fresh bundle: `make build-web`
  3. Dry-run preflight (writes nothing, restarts nothing): `bash scripts/deploy-react-flask.sh --dry-run`
  4. Full trainer-safe deploy: `bash scripts/deploy-react-flask.sh` *(uses [scripts/lib/preflight.sh](scripts/lib/preflight.sh); detects `WT == LIVE` to skip self-copy/`rm -rf` and preserve `.venv`-aware `portal/run_portal.sh`; refuses stale `dist/` [exit 13/14] or in-cgroup trainer [exit 10]; verifies `/health`, `2` guest routes, `/`, `/architecture/`, `/pricing/`, `/symonchat/`, `/administration/`, and `401` on unauthenticated `/api/admin/minio/checkpoints`)*
  5. Rollback if needed: `BACKUP=/path/to/backup bash scripts/rollback-react-flask.sh --dry-run` (then without `--dry-run`; restores all backed-up templates, backend files, `portal/web/src`, and `portal/web/dist`; for in-place code rollback to an earlier commit, restore the pre-build `dist/` snapshot plus the prior commit's files)
- **Outputs / Success:** Prints backup directory path, `flask_app imports OK`, `symonstack.service` healthy on `:8000`/`:9100`, canonical routes `200`, and `/api/admin/minio/checkpoints` `401`.
- **Common failure / recovery:** Exit `10` means a trainer is inside `symonstack.service`'s cgroup or `pgrep` failed — wait for training to finish or detach the trainer before retrying. Exit `14` means `portal/web/src` is newer than `dist/` — run `make build-web`.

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

Maintenance reference only — users navigate directly through the shared drawer ([SiteDrawerNav.jsx](portal/web/src/components/SiteDrawerNav.jsx)), bottom bar ([AppShell.jsx](portal/web/src/components/AppShell.jsx)), and page CTAs driven by [destinations.js](portal/web/src/nav/destinations.js). Drawer visibility is UX-only; real authorization is enforced server-side in [portal/flask_app.py](portal/flask_app.py) (`PROTECTED_MOUNTS` -> `GET /api/auth/check`), [auth_hook.py](engine/api/hooks/auth_hook.py) (`ADMIN_ONLY_SLUGS`), and [engine/api/app.py](engine/api/app.py).

| Canonical Path | Page / Surface | Allowed Roles | Server Enforcement | Legacy `301` Aliases | Drawer Group |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/` | Overview (Landing) | Public (`guest`, `customer`, `member`, `admin`/`owner`) | Public `200` | `/overview`, `/home` | Explore |
| `/architecture/` | Architecture / Stack | Public | Public `200` | `/stack` | Explore |
| `/pricing/` | Token Pack Pricing | Public | Public `200` | — | Explore |
| `/symonchat/` | SymonChat (guest trial + metered chat + Stripe top-ups) | Public (`guest` trial / signed-in accounts) | Public shell; `/api/chat*` & `/api/billing/*` enforce session/wallet | `/chat` | Apps |
| `/learn/` | Learn — Live Teaching Studio ([LearnPage.jsx](portal/web/src/pages/LearnPage.jsx); distinct from batch GPU Training) | `owner`, `admin` | Flask `302 /administration/?next=...` (`401`) or `403` (wrong role); `POST /api/teach` & `GET /api/memory` admin-only | `/teach` | Apps |
| `/symontraining/` | Training — Batch GPU Dashboard ([portal/index.html](portal/index.html)) | `owner`, `admin` | Flask `302` (`401`) / `403` (wrong role); `/api/training/*` admin-only | `/training` | Apps |
| `/administration/` (+ `users/`, `billing/`, `routes/`, `sessions/`) | Administration Dashboard + Sign-in / Invite Setup (`?setup=`) & `?next=` return | Sign-in gate public; dashboard & `/api/admin/*` `owner`/`admin` only | Bare `/administration/` renders sign-in or Access Restricted; sub-tabs enforce Flask `302`/`403` + API `401`/`403` | `/admin` | Apps (`admin` only) |
| `/administration/minio/` | MinIO Read-Only Checkpoint Browser (same-origin via `GET /api/admin/minio/checkpoints`; zero raw console/S3/loopback/private-path exposure) | `owner`, `admin` | Flask `302` (`401`) / `403` (wrong role); `require_logged_in_admin` on API | `/minio`, `/checkpoints` | Apps (nested under **Administration**) |
| `/portal/` | Control Portal (System, Chat, Live Teach, MCP, Admin) | `owner`, `admin` | Flask `302` (`401`) / `403` (wrong role) | — | Apps |
| `/design-preview/` | Static Design Preview (0 API calls) | Static preview; surfaced in drawer for `owner`/`admin` | Static `200` (no data/API calls) | — | Tools (`admin` only) |
| Custom DB routes (e.g. `/<slug>/`) | Member-granted routes from `user.accessible_routes` | Explicitly granted `member`/`customer` + `admin` | `/api/auth/check` DB route grant | — | My Access (dynamic) |
| Unknown paths | Honest `404 — Page Not Found` ([NotFoundPage.jsx](portal/web/src/pages/NotFoundPage.jsx)) | Public | HTTP `404` (no silent homepage fallback) | — | — |

- **Homepage guest Chat journey (single implementation, no duplicate mini-chat):** Clicking **Chat with Symon** (`#btn-home-chat-symon`) on `/` transitions directly to `/symonchat/` without prompting for sign-in or typing a URL. Guests use the single canonical limited preview (`GET /symonchat/api/chat/guest-status` + `POST /symonchat/api/chat/guest` — prefixed with `/symonchat` so Caddy's `flush_interval -1` applies to SSE streaming). After `3` streamed turns (`3 -> 2 -> 1 -> 0`), `#sc-guest-exhausted-banner` appears with a direct **Sign in** button, the 4th attempt is capped client-side & `402`-enforced server-side, and the user is handed off to Sign In / Create Account (`#sc-auth-view`).
- **Non-page / internal endpoints (kept out of browser navigation):** Raw JSON/SSE/MCP APIs (`/api/*`, `/v1/*`, `/mcp/*`, `/health`), external Caddy docs proxy (`/docs*`, `/openapi.json*`, `/symon_links/*` -> `127.0.0.1:65080`), and loopback-only daemons (`:9000` MinIO S3, `:9001` MinIO Console, `:9100` FastAPI, `:9200` `llama-server`, `:9300` MCP HTTP).

---

## 10. Runbook H — Automated Tests and Verification

- **Start in:** `cd /home/google/SymonStack`
- **Canonical Commands (single entry per suite):**
  - **All 4 suites together:** `make test`
  - **CPU-only security, billing, navigation, guest-chat, MinIO browser, recovery and repro-SFT unit suite (65 tests, zero GPU):** `CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v` ([tests/](tests/))
  - **Site navigation, homepage guest chat, server auth & MinIO checkpoint browser suite (reproducible standalone, builds Vite into a temp dir without touching live `portal/web/dist/`):** `CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 .venv/bin/python -m unittest tests/test_site_navigation_and_minio.py -v` ([test_site_navigation_and_minio.py](tests/test_site_navigation_and_minio.py)) — exercises Flask routes/aliases/`404`/`302`/`403`, `GET /api/admin/minio/checkpoints` anti-leakage, plus Linux Headless Chromium CDP front-door journeys across Guest (homepage **Chat with Symon** → `/symonchat/` without sign-in → 3 streamed replies → exhausted-quota banner, `402` server cap & sign-in handoff), Customer (stubbed 20-token chat streaming & `402` exhaustion), Member (custom route grant), and Owner/Admin at `320x568`, `390x844` (mobile emulation), and `1280x900` (desktop). *(Real iOS Safari is not available on Debian Linux; verify on an iPhone after an approved deploy.)*
  - **Disposable deploy/rollback preflight suite (22 tests, zero live changes — includes T18 same-tree in-place deploy safety & T19 full templates/backend/`src`/`dist` rollback round-trip):** `make test-preflight` ([scripts/test-preflight.sh](scripts/test-preflight.sh))
  - **7-part live stack E2E suite (spins up temp API/MCP/Portal servers):** `make test-stack` ([tests/verify_stack.py](tests/verify_stack.py))
  - **10-part SymonTraining standalone/CUDA/PDF suite:** `make test-training` ([SymonTraining/test_all.py](SymonTraining/test_all.py))
  - **Graphite browser & stubbed 402 wallet check:** `bash tests/run_graphite_checks.sh` ([test_graphite_browser_checks.py](tests/test_graphite_browser_checks.py))
- **Success:** Every suite exits `0` with `OK` / `ALL ... PASSED` / `0 fail`.

---

## 11. Receipts, Machine-Specific Dependencies and Full Inventory

- **Sanitized Receipts (`CURRENT`):**
  - Checkpoint Backup & Conflict-Safe S3 Receipt: [2026-12-09-checkpoint-backup-receipt.md](SymonTraining/docs/receipts/2026-12-09-checkpoint-backup-receipt.md)
  - MinIO Storage Relocation and 20/20 S3 SHA-256 Receipt: [2026-12-09-minio-storage-relocation.md](SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md)
  - Paired 36k -> Chat SFT Baseline Receipt: [2026-12-09-sft-baseline-receipt.md](SymonTraining/docs/receipts/2026-12-09-sft-baseline-receipt.md)
  - Layout Consolidation Receipt and Exceptions: [2026-12-09-layout-consolidation.md](SymonTraining/docs/receipts/2026-12-09-layout-consolidation.md)
  - Local Reconciliation Log and CPU Test Receipt: [2026-12-08-reconciliation.md](SymonTraining/docs/receipts/2026-12-08-reconciliation.md) · [2026-12-08-test-receipt.md](SymonTraining/docs/receipts/2026-12-08-test-receipt.md)
- **Full Per-Category Physical File Inventory (287 files):** [SymonTraining/docs/FILE-INVENTORY.md](SymonTraining/docs/FILE-INVENTORY.md)
- **Reference Docs and Theory (`REFERENCE-ONLY`):** [README.md](README.md) · [PORTS.md](PORTS.md) · [SymonTraining/docs/HANDOFF.md](SymonTraining/docs/HANDOFF.md) · [PROJECT_ASSESSMENT.md](SymonTraining/docs/PROJECT_ASSESSMENT.md) · [theory.md](SymonTraining/docs/theory.md) · [evidence.md](SymonTraining/docs/evidence.md) · [create.md](SymonTraining/docs/create.md)
- **Machine-Specific Host Dependencies (outside Git checkout):**
  - Systemd units (`~/.config/systemd/user/symonstack.service` -> `systemd/symonstack.service`, `~/.config/systemd/user/symonstack.service.d/react-flask.conf`, `~/.config/systemd/user/minio.service` + rollback backup `minio.service.pre-move-20261209.bak`) — verify with `systemctl --user is-active symonstack.service minio.service`.
  - Reverse proxy (`/etc/caddy/Caddyfile`, reference in [portal/caddy_symontraining.caddy](portal/caddy_symontraining.caddy)) — verify with `systemctl is-active caddy`.
  - Temporary MinIO rollback folder (`/home/google/minio-data`, rollback only; active store is now in-project at `engine/storage/minio-data/`, gitignored), HuggingFace cache (`~/.cache/huggingface`), protected credential files (`~/.config/symon/stripe.env`, `~/.config/minio/env`).
  - Third-party C++ build clone (`engine/cpp/src/llama.cpp`, gitignored; rebuilt anytime via `make build-cpp`).
  - Git provenance: single canonical checkout `/home/google/SymonStack` on branch `main`; integration branch ref `reconcile/2026-12-08-integration` is preserved inside `.git` with no separate sibling worktree remaining.
