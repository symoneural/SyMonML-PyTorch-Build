# Symon-Read (`symon-read`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> TEXT` · Wave `A / FIRST` (ASAP Priority #6)  
> **Engine:** `training/engines/vision_cnn/`  
> **Shared Core Checkpoint:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-read/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-read` |
| **Visual Job** | Read exact characters (nameplate/doc crop -> literal text, confidence & bbox) |
| **Input -> Output** | `IMAGE -> TEXT` |
| **Architecture Target** | 10-60M OCR detector + recognizer; not an LLM |
| **Closest Reference** | [PP-OCRv5 mobile (Lightweight detect + read)](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_safetensors) *(reference weights not bundled)* |
| **Shared Engine** | `training/engines/vision_cnn/` |
| **Shared Core Weights** | `training/engines/vision_cnn/core/symon_vision_core.safetensors` |
| **Build Wave & Priority** | `A / FIRST` · Priority #6 |
| **RTX 5070 Ti Serve Budget** | 1-3 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 20-120 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Exact-string accuracy; flag uncertain digits instead of completing them |
| **Commercial Policy Guard** | Synthetic & owned nameplate labels only; never autocomplete unreadable digits |

### Primary Owned Training Sources
- Synthetic and owned labels with glare, rotation and wear; hold out label designs

---

## 2. Workspace Layout (Isolated to `symon-read`)

```text
SymonStack/
├── docs/symon-read.md
├── scripts/symon-read/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-read/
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
bash scripts/symon-read/01_preflight.sh
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-read/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon-read/02_prepare_data.sh
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon-read/03_train.sh check   # safe offline verification
bash scripts/symon-read/03_train.sh smoke                             # short verified run + held-out eval + core export
bash scripts/symon-read/03_train.sh run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-read/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-read/exports/`:

```bash
bash scripts/symon-read/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon-read/05_commission.sh
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Read** (`symon-read`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
