# Symon-Sticker (`symon-sticker`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> PNG` · Wave `A / FIRST · ASAP #1` (ASAP Priority #1)  
> **Engine:** `training/engines/vision_cnn/`  
> **Shared Core Checkpoint:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-sticker/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-sticker` |
| **Visual Job** | Cut out the subject (photo -> transparent RGBA PNG + optional outline) |
| **Input -> Output** | `IMAGE -> PNG` |
| **Architecture Target** | 20-120M segmentation and alpha matting; deterministic outline post-process |
| **Closest Reference** | Symon First-Party Foreground Alpha Matting U-Net CNN |
| **Shared Engine** | `training/engines/vision_cnn/` |
| **Shared Core Weights** | `training/engines/vision_cnn/core/symon_vision_core.safetensors` |
| **Build Wave & Priority** | `A / FIRST · ASAP #1` · Priority #1 |
| **RTX 5070 Ti Serve Budget** | 2-4 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 40-240 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Boundary accuracy and clean alpha; preserve original subject and colors |
| **Commercial Policy Guard** | Owned photos & alpha masks only; hair/cables/clutter held out from training |

### Primary Owned Training Sources
- Owned photos with masks and soft edges; hold out hair, cables, and clutter

---

## 2. Workspace Layout (Isolated to `symon-sticker`)

```text
SymonStack/
├── docs/symon-sticker.md
├── scripts/symon-sticker/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-sticker/
    ├── README.md
    ├── recipe.json
    ├── data/
    ├── checkpoints/
    ├── runs/
    └── exports/
```

---

## 3. Step-by-Step Build, Controlled Speedups & Core Reuse

### Step 1 — GPU, Engine & Environment Preflight
Switch to AMD-only X11 compute mode (`sudo gpu-compute compute --restart`) when claiming full NVIDIA 16 GB VRAM, and ensure no competing LLM trainer holds the GPU before launching CUDA runs:

```bash
bash scripts/symon_model_ops.sh symon-sticker preflight
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-sticker/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon_model_ops.sh symon-sticker prepare
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon_model_ops.sh symon-sticker train check   # safe offline verification
bash scripts/symon_model_ops.sh symon-sticker train smoke                             # short verified run + held-out eval + core export
bash scripts/symon_model_ops.sh symon-sticker train run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-sticker/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-sticker/exports/`:

```bash
bash scripts/symon_model_ops.sh symon-sticker export
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon_model_ops.sh symon-sticker commission
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Sticker** (`symon-sticker`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
