# Symon-14B-Core (`symon-14b-core`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/transformer_torch/`  
> **Live WebUI Monitor:** `/portal/models/symon-14b-core/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-14b-core` |
| **Core Architecture** | Dense generalist flagship |
| **Closest Reference** | Symon First-Party Dense Flagship Transformer (14B YaRN) |
| **Shared Engine** | `training/engines/transformer_torch/` |
| **Context Stage** | 32k-128k YaRN |
| **Post-Training RL / Alignment** | DPO + rubric RL |
| **RTX 5070 Ti Serve Fit** | ~9-11 GB VRAM (Q4_K_M) |
| **RTX 5070 Ti Trainability** | LoRA / SFT on Symon-trained trunk only (scratch requires cluster) |
| **Estimated Commercial Time** | ~1-2+ months cluster scratch on 512-2048x H100 (zero external base weights) |
| **Estimated Disk Footprint** | ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M |

### Primary Training Sources
- Web crawl + STEM textbooks + multilingual + synthetic SFT/DPO

---

## 2. Workspace Layout (Isolated to `symon-14b-core`)

```text
SymonStack/
├── docs/symon-14b-core.md
├── scripts/symon-14b-core/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-14b-core/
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
bash scripts/symon_model_ops.sh symon-14b-core preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-14b-core/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-14b-core prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-14b-core train check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-14b-core/data/:
bash scripts/symon_model_ops.sh symon-14b-core train run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-14b-core/` (or `http://127.0.0.1:8000/portal/models/symon-14b-core/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-14b-core export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-14b-core commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-14B-Core** (`symon-14b-core`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
