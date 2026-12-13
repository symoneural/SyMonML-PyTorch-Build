# Symon-Restore (`symon-restore`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> IMAGE` · Wave `A / FIRST` (ASAP Priority #5)  
> **Engine:** `training/engines/vision_cnn/`  
> **Shared Core Checkpoint:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-restore/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-restore` |
| **Visual Job** | Recover real detail (noisy or blurred photo -> cleaner photo) |
| **Input -> Output** | `IMAGE -> IMAGE` |
| **Architecture Target** | 20-40M residual CNN or image U-Net; one pass, no diffusion |
| **Closest Reference** | Symon First-Party Direct Residual Image Restoration CNN |
| **Shared Engine** | `training/engines/vision_cnn/` |
| **Shared Core Weights** | `training/engines/vision_cnn/core/symon_vision_core.safetensors` |
| **Build Wave & Priority** | `A / FIRST` · Priority #5 |
| **RTX 5070 Ti Serve Budget** | 2-4 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 40-80 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Noise reduction without erasing defects; preserve edges and printed digits |
| **Commercial Policy Guard** | Owned clean photos split strictly by physical object_id; zero unverified external weights bundled |

### Primary Owned Training Sources
- Owned clean photos with synthetic and real camera noise; split by physical object

---

## 2. Workspace Layout (Isolated to `symon-restore`)

```text
SymonStack/
├── docs/symon-restore.md
├── scripts/symon-restore/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-restore/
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
bash scripts/symon_model_ops.sh symon-restore preflight
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-restore/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon_model_ops.sh symon-restore prepare
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon_model_ops.sh symon-restore train check   # safe offline verification
bash scripts/symon_model_ops.sh symon-restore train smoke                             # short verified run + held-out eval + core export
bash scripts/symon_model_ops.sh symon-restore train run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-restore/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-restore/exports/`:

```bash
bash scripts/symon_model_ops.sh symon-restore export
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon_model_ops.sh symon-restore commission
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Restore** (`symon-restore`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
