# Symon-12B-Vision (`symon-12b-vision`) — Build, Training & Commissioning Guide

> **Model Status:** `planned_recipe`  
> **Engine:** `training/engines/multimodal_omni/`  
> **Live WebUI Monitor:** `/portal/models/symon-12b-vision/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-12b-vision` |
| **Core Architecture** | Dense Vision-Language multimodal (text + image) |
| **Closest Reference** | [google/gemma-3-12b-it](https://huggingface.co/google/gemma-3-12b-it) |
| **Shared Engine** | `training/engines/multimodal_omni/` |
| **Context Stage** | 128k interleaved sliding-window attention |
| **Post-Training RL / Alignment** | Multimodal RLHF |
| **RTX 5070 Ti Serve Fit** | ~8-10 GB VRAM (Q4_K_M + vision) |
| **RTX 5070 Ti Trainability** | Vision-LoRA / VLM SFT |
| **Estimated Commercial Time** | ~2-4 weeks on 512-1024x H100 from scratch (hrs-2 days Vision-LoRA on 5070 Ti) |
| **Estimated Disk Footprint** | ~24.4 GB BF16 / ~6.8-7.5 GB Q4_K_M + mmproj |

### Primary Training Sources
- Web text + paired image-text, OCR docs, charts, UI screenshots

---

## 2. Workspace Layout (Isolated to `symon-12b-vision`)

```text
SymonStack/
├── docs/symon-12b-vision.md
├── scripts/symon-12b-vision/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-12b-vision/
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
Switch to AMD-only X11 compute mode (`bash scripts/gpu_compute_mode.sh compute`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/multimodal_omni/`:

```bash
bash scripts/symon-12b-vision/01_preflight.sh
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-12b-vision/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon-12b-vision/02_prepare_data.sh
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon-12b-vision/03_train.sh check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-12b-vision/data/:
bash scripts/symon-12b-vision/03_train.sh run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-12b-vision/` (or `http://127.0.0.1:8000/portal/models/symon-12b-vision/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon-12b-vision/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon-12b-vision/05_commission.sh
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-12B-Vision** (`symon-12b-vision`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
