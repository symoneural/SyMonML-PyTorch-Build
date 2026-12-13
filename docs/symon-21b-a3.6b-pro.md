# Symon-21B-A3.6B-Pro (`symon-21b-a3.6b-pro`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/transformer_torch/`  
> **Live WebUI Monitor:** `/portal/models/symon-21b-a3.6b-pro/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-21b-a3.6b-pro` |
| **Core Architecture** | Sparse MoE + RLVR (32 experts, top-4 active, ~3.6B active) |
| **Closest Reference** | Symon First-Party Sparse MoE Transformer (32 Experts, Top-4) |
| **Shared Engine** | `training/engines/transformer_torch/` |
| **Context Stage** | 128k Context Parallel |
| **Post-Training RL / Alignment** | Heavy GRPO/RLVR + configurable reasoning effort |
| **RTX 5070 Ti Serve Fit** | ~15-16 GB VRAM (MXFP4) |
| **RTX 5070 Ti Trainability** | Cluster MoE scratch trunk (local MoE prototypes at <=1B on 5070 Ti) |
| **Estimated Commercial Time** | ~weeks cluster scratch on 512-2048x H100/H200 (zero external base weights) |
| **Estimated Disk Footprint** | ~42 GB BF16 / ~11.3-13.8 GB MXFP4/Q4 |

### Primary Training Sources
- Filtered STEM/web docs + multi-channel analysis/final traces + tool/sandbox traces

---

## 2. Workspace Layout (Isolated to `symon-21b-a3.6b-pro`)

```text
SymonStack/
├── docs/symon-21b-a3.6b-pro.md
├── scripts/symon-21b-a3.6b-pro/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-21b-a3.6b-pro/
    ├── README.md
    ├── recipe.json
    ├── data/
    ├── checkpoints/
    ├── runs/
    └── exports/
```

---

## 3. Step-by-Step Build & Setup

### Step 1 — GPU, Engine & Environment Preflight
Switch to AMD-only X11 compute mode (`sudo gpu-compute compute --restart`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/transformer_torch/`:

```bash
bash scripts/symon_model_ops.sh symon-21b-a3.6b-pro preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-21b-a3.6b-pro/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-21b-a3.6b-pro prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-21b-a3.6b-pro train check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-21b-a3.6b-pro/data/:
bash scripts/symon_model_ops.sh symon-21b-a3.6b-pro train run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-21b-a3.6b-pro/` (or `http://127.0.0.1:8000/portal/models/symon-21b-a3.6b-pro/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-21b-a3.6b-pro export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-21b-a3.6b-pro commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-21B-A3.6B-Pro** (`symon-21b-a3.6b-pro`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
