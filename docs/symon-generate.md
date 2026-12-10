# Symon-Generate (`symon-generate`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `TEXT -> IMAGE` · Wave `C / LATER · ASAP #3` (ASAP Priority #3)  
> **Engine:** `training/engines/latent_diffusion/`  
> **Shared Core Checkpoint:** `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-generate/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-generate` |
| **Visual Job** | Create a new image (short text prompt -> original picture) |
| **Input -> Output** | `TEXT -> IMAGE` |
| **Architecture Target** | 200-500M total: text encoder, latent denoiser and image autoencoder |
| **Closest Reference** | [Stable Diffusion v1 (Text-conditioned diffusion)](https://huggingface.co/CompVis/stable-diffusion-v1-4) *(reference weights not bundled)* |
| **Shared Engine** | `training/engines/latent_diffusion/` |
| **Shared Core Weights** | `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors` |
| **Build Wave & Priority** | `C / LATER · ASAP #3` · Priority #3 |
| **RTX 5070 Ti Serve Budget** | 6-12 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 400-1,000 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Prompt adherence on new combinations; diversity and memorization checks |
| **Commercial Policy Guard** | Licensed or first-party captioned scenes only; diversity & memorization verified |

### Primary Owned Training Sources
- Licensed or first-party captioned images; begin with a narrow class of scenes

---

## 2. Workspace Layout (Isolated to `symon-generate`)

```text
SymonStack/
├── docs/symon-generate.md
├── scripts/symon-generate/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-generate/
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
bash scripts/symon-generate/01_preflight.sh
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-generate/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon-generate/02_prepare_data.sh
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon-generate/03_train.sh check   # safe offline verification
bash scripts/symon-generate/03_train.sh smoke                             # short verified run + held-out eval + core export
bash scripts/symon-generate/03_train.sh run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-generate/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-generate/exports/`:

```bash
bash scripts/symon-generate/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon-generate/05_commission.sh
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Generate** (`symon-generate`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
