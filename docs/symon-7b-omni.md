# Symon-7B-Omni (`symon-7b-omni`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/multimodal_omni/`  
> **Live WebUI Monitor:** `/portal/models/symon-7b-omni/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-7b-omni` |
| **Core Architecture** | End-to-end Voice + Vision + Text Thinker-Talker Omni |
| **Closest Reference** | Symon First-Party Dual Thinker-Talker Voice+Vision Omni (7B) |
| **Shared Engine** | `training/engines/multimodal_omni/` |
| **Context Stage** | Multimodal temporal sync (TMRoPE) |
| **Post-Training RL / Alignment** | Audio prosody + helpfulness RL |
| **RTX 5070 Ti Serve Fit** | ~7-10 GB VRAM (Q4/AWQ) |
| **RTX 5070 Ti Trainability** | Adapter SFT (modalities/) |
| **Estimated Commercial Time** | ~2-4 weeks on 256-512x H100 from scratch (~1-3 days adapter SFT on 5070 Ti) |
| **Estimated Disk Footprint** | ~15-22 GB BF16 / ~5.5-7.5 GB Q4/AWQ |

### Primary Training Sources
- Text + ASR/speech audio + video/image pairs + speech transcripts

---

## 2. Workspace Layout (Isolated to `symon-7b-omni`)

```text
SymonStack/
├── docs/symon-7b-omni.md
├── scripts/symon-7b-omni/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-7b-omni/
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
Switch to AMD-only X11 compute mode (`sudo gpu-compute compute --restart`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/multimodal_omni/`:

```bash
bash scripts/symon_model_ops.sh symon-7b-omni preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-7b-omni/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-7b-omni prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-7b-omni train check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-7b-omni/data/:
bash scripts/symon_model_ops.sh symon-7b-omni train run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-7b-omni/` (or `http://127.0.0.1:8000/portal/models/symon-7b-omni/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-7b-omni export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-7b-omni commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-7B-Omni** (`symon-7b-omni`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
