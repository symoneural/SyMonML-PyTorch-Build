# Symon-Inspect (`symon-inspect`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> MAP` · Wave `B / NEXT` (ASAP Priority #7)  
> **Engine:** `training/engines/vision_cnn/`  
> **Shared Core Checkpoint:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-inspect/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-inspect` |
| **Visual Job** | Flag unusual regions (machine image -> defect heatmap or unverified result) |
| **Input -> Output** | `IMAGE -> MAP` |
| **Architecture Target** | 10-80M CNN anomaly/detection encoder; begin with one part type |
| **Closest Reference** | Symon First-Party Patch Anomaly CNN (MVTec Excluded) |
| **Shared Engine** | `training/engines/vision_cnn/` |
| **Shared Core Weights** | `training/engines/vision_cnn/core/symon_vision_core.safetensors` |
| **Build Wave & Priority** | `B / NEXT` · Priority #7 |
| **RTX 5070 Ti Serve Budget** | 2-4 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 20-160 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Report missed defects and false rejects at a fixed threshold; no auto-pass |
| **Commercial Policy Guard** | STRICT BLOCK on MVTec benchmark data for commercial training or validation (REV 03 footnote 1) |

### Primary Owned Training Sources
- Good parts plus documented defect examples; split by part and production batch (NO MVTec)

---

## 2. Workspace Layout (Isolated to `symon-inspect`)

```text
SymonStack/
├── docs/symon-inspect.md
├── scripts/symon-inspect/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-inspect/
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
bash scripts/symon_model_ops.sh symon-inspect preflight
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-inspect/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon_model_ops.sh symon-inspect prepare
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon_model_ops.sh symon-inspect train check   # safe offline verification
bash scripts/symon_model_ops.sh symon-inspect train smoke                             # short verified run + held-out eval + core export
bash scripts/symon_model_ops.sh symon-inspect train run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-inspect/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-inspect/exports/`:

```bash
bash scripts/symon_model_ops.sh symon-inspect export
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon_model_ops.sh symon-inspect commission
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Inspect** (`symon-inspect`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
