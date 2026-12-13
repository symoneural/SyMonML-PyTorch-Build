# Symon-Repair (`symon-repair`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `MASKED -> IMAGE` · Wave `C / LATER` (ASAP Priority #9)  
> **Engine:** `training/engines/latent_diffusion/`  
> **Shared Core Checkpoint:** `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-repair/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-repair` |
| **Visual Job** | Fill a selected region (photo + edit mask -> plausible fill inside mask) |
| **Input -> Output** | `MASKED -> IMAGE` |
| **Architecture Target** | 100-300M total: mask-conditioned latent diffusion; copy unmasked pixels back |
| **Closest Reference** | Symon First-Party Mask-Guided Latent Inpainting Diffusion |
| **Shared Engine** | `training/engines/latent_diffusion/` |
| **Shared Core Weights** | `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors` |
| **Build Wave & Priority** | `C / LATER` · Priority #9 |
| **RTX 5070 Ti Serve Budget** | 5-10 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 200-600 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Outside mask must be bit-identical; inside-mask quality on unseen holes |
| **Commercial Policy Guard** | Owned clean images with synthetic holes/scratches; outside-mask bytes strictly preserved |

### Primary Owned Training Sources
- Owned clean images with synthetic scratches, holes and occlusions

---

## 2. Workspace Layout (Isolated to `symon-repair`)

```text
SymonStack/
├── docs/symon-repair.md
├── scripts/symon-repair/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-repair/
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
bash scripts/symon_model_ops.sh symon-repair preflight
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-repair/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon_model_ops.sh symon-repair prepare
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon_model_ops.sh symon-repair train check   # safe offline verification
bash scripts/symon_model_ops.sh symon-repair train smoke                             # short verified run + held-out eval + core export
bash scripts/symon_model_ops.sh symon-repair train run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-repair/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-repair/exports/`:

```bash
bash scripts/symon_model_ops.sh symon-repair export
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon_model_ops.sh symon-repair commission
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Repair** (`symon-repair`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
