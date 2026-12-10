# Symon-Compare (`symon-compare`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `2 IMAGES -> MAP` · Wave `B / NEXT` (ASAP Priority #8)  
> **Engine:** `training/engines/vision_cnn/`  
> **Shared Core Checkpoint:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-compare/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-compare` |
| **Visual Job** | Find what changed (reference + new view -> aligned change map & alignment status) |
| **Input -> Output** | `2 IMAGES -> MAP` |
| **Architecture Target** | 20-100M paired encoder and change head; align images before comparing |
| **Closest Reference** | [ChangeFormer (Paired-image change detection)](https://huggingface.co/HZDR-FWGEL/UCD-MNCD256-ChangeFormer) *(reference weights not bundled)* |
| **Shared Engine** | `training/engines/vision_cnn/` |
| **Shared Core Weights** | `training/engines/vision_cnn/core/symon_vision_core.safetensors` |
| **Build Wave & Priority** | `B / NEXT` · Priority #8 |
| **RTX 5070 Ti Serve Budget** | 2-5 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 40-200 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Ignore lighting or pose drift; localize real changes and mark failed alignment |
| **Commercial Policy Guard** | Owned before/after inspection views only |

### Primary Owned Training Sources
- Owned before/after views with labeled changes and no-change nuisances

---

## 2. Workspace Layout (Isolated to `symon-compare`)

```text
SymonStack/
├── docs/symon-compare.md
├── scripts/symon-compare/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-compare/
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
bash scripts/symon-compare/01_preflight.sh
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-compare/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon-compare/02_prepare_data.sh
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon-compare/03_train.sh check   # safe offline verification
bash scripts/symon-compare/03_train.sh smoke                             # short verified run + held-out eval + core export
bash scripts/symon-compare/03_train.sh run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-compare/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-compare/exports/`:

```bash
bash scripts/symon-compare/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon-compare/05_commission.sh
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Compare** (`symon-compare`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
