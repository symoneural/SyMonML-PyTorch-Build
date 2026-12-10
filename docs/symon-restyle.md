# Symon-Restyle (`symon-restyle`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> IMAGE` · Wave `C / LATER · ASAP #4` (ASAP Priority #4)  
> **Engine:** `training/engines/latent_diffusion/`  
> **Shared Core Checkpoint:** `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-restyle/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-restyle` |
| **Visual Job** | Redraw, not restore (source photo -> chosen style preset; no text needed in v1) |
| **Input -> Output** | `IMAGE -> IMAGE` |
| **Architecture Target** | 150-350M total: image-conditioned latent diffusion; fixed style presets |
| **Closest Reference** | [ControlNet (Image structure control)](https://huggingface.co/lllyasviel/sd-controlnet-canny) *(reference weights not bundled)* |
| **Shared Engine** | `training/engines/latent_diffusion/` |
| **Shared Core Weights** | `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors` |
| **Build Wave & Priority** | `C / LATER · ASAP #4` · Priority #4 |
| **RTX 5070 Ti Serve Budget** | 6-10 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 300-700 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Same silhouette and pose; blind style check on unseen subjects |
| **Commercial Policy Guard** | Paired renders from owned assets & documented transforms only |

### Primary Owned Training Sources
- Paired source/reference renders from owned assets and documented transformations

---

## 2. Workspace Layout (Isolated to `symon-restyle`)

```text
SymonStack/
├── docs/symon-restyle.md
├── scripts/symon-restyle/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-restyle/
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
Switch to AMD-only X11 compute mode (`bash scripts/gpu_compute_mode.sh compute`) when claiming full NVIDIA 16 GB VRAM, and ensure no competing LLM trainer holds the GPU before launching CUDA runs:

```bash
bash scripts/symon-restyle/01_preflight.sh
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-restyle/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon-restyle/02_prepare_data.sh
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon-restyle/03_train.sh check   # safe offline verification
bash scripts/symon-restyle/03_train.sh smoke                             # short verified run + held-out eval + core export
bash scripts/symon-restyle/03_train.sh run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-restyle/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-restyle/exports/`:

```bash
bash scripts/symon-restyle/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon-restyle/05_commission.sh
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Restyle** (`symon-restyle`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
