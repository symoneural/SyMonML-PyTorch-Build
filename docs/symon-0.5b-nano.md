# Symon-0.5B-Nano (`symon-0.5b-nano`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/transformer_torch/`  
> **Live WebUI Monitor:** `/portal/models/symon-0.5b-nano/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-0.5b-nano` |
| **Core Architecture** | Dense causal LM (edge chat tier) |
| **Closest Reference** | Symon First-Party Edge Dense Transformer (GQA) |
| **Shared Engine** | `training/engines/transformer_torch/` |
| **Context Stage** | 8k-32k RoPE |
| **Post-Training RL / Alignment** | DPO / online preference |
| **RTX 5070 Ti Serve Fit** | < 1 GB VRAM (BF16 or Q8) |
| **RTX 5070 Ti Trainability** | Full from scratch (~360M-500M) with larger corpus |
| **Estimated Commercial Time** | ~1-3 days scratch on 1x RTX 5070 Ti (~days on 64x H100 at 4T+ tok) |
| **Estimated Disk Footprint** | ~0.7-1.2 GB BF16 / ~250-450 MB Q4_K_M |

### Primary Training Sources
- FineWeb-Edu + DCLM + The Stack + SmolTalk + synthetic SFT/DPO

---

## 2. Workspace Layout (Isolated to `symon-0.5b-nano`)

```text
SymonStack/
├── docs/symon-0.5b-nano.md
├── scripts/symon-0.5b-nano/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-0.5b-nano/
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
bash scripts/symon_model_ops.sh symon-0.5b-nano preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-0.5b-nano/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-0.5b-nano prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-0.5b-nano train check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-0.5b-nano/data/:
bash scripts/symon_model_ops.sh symon-0.5b-nano train run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-0.5b-nano/` (or `http://127.0.0.1:8000/portal/models/symon-0.5b-nano/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-0.5b-nano export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-0.5b-nano commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-0.5B-Nano** (`symon-0.5b-nano`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
