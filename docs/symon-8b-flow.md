# Symon-8B-Flow (`symon-8b-flow`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/hybrid_mamba/`  
> **Live WebUI Monitor:** `/portal/models/symon-8b-flow/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-8b-flow` |
| **Core Architecture** | Mamba-2 SSM + attention hybrid |
| **Closest Reference** | Symon First-Party Mamba-2 SSM + Attention Hybrid (8B) |
| **Shared Engine** | `training/engines/hybrid_mamba/` |
| **Context Stage** | 128k+ (near-flat KV memory) |
| **Post-Training RL / Alignment** | ProRL / preference tuning |
| **RTX 5070 Ti Serve Fit** | ~5-8 GB VRAM (Q4/FP8) |
| **RTX 5070 Ti Trainability** | LoRA / small Mamba prototypes |
| **Estimated Commercial Time** | ~1-3 weeks cluster scratch on 256-512x H100 (zero external base weights) |
| **Estimated Disk Footprint** | ~16 GB BF16 / ~4.8-5.5 GB Q4_K_M |

### Primary Training Sources
- Web/book/code long-document streams (128k+) + tool/instruction sets

---

## 2. Workspace Layout (Isolated to `symon-8b-flow`)

```text
SymonStack/
├── docs/symon-8b-flow.md
├── scripts/symon-8b-flow/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-8b-flow/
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
Switch to AMD-only X11 compute mode (`sudo gpu-compute compute --restart`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/hybrid_mamba/`:

```bash
bash scripts/symon_model_ops.sh symon-8b-flow preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-8b-flow/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-8b-flow prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-8b-flow train check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-8b-flow/data/:
bash scripts/symon_model_ops.sh symon-8b-flow train run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-8b-flow/` (or `http://127.0.0.1:8000/portal/models/symon-8b-flow/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-8b-flow export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-8b-flow commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-8B-Flow** (`symon-8b-flow`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
