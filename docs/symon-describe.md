# Symon-Describe (`symon-describe`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> TEXT` · Wave `C / LATER` (ASAP Priority #10)  
> **Engine:** `training/engines/multimodal_omni/`  
> **Shared Core Checkpoint:** `training/symon-322m-instruct/pretrain/checkpoints/best.pt (text trunk compatibility)`  
> **Live WebUI Monitor:** `/portal/models/symon-describe/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-describe` |
| **Visual Job** | Explain what is visible (image -> grounded caption or Q&A + abstain) |
| **Input -> Output** | `IMAGE -> TEXT` |
| **Architecture Target** | 120-360M total: vision encoder + compact text decoder; narrow first-party scope |
| **Closest Reference** | [SmolVLM-256M (Compact vision-language)](https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct) *(reference weights not bundled)* |
| **Shared Engine** | `training/engines/multimodal_omni/` |
| **Shared Core Weights** | `training/symon-322m-instruct/pretrain/checkpoints/best.pt (text trunk compatibility)` |
| **Build Wave & Priority** | `C / LATER` · Priority #10 |
| **RTX 5070 Ti Serve Budget** | 3-8 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 240-720 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Score grounded facts; reject invented labels, objects and readings |
| **Commercial Policy Guard** | Owned captioned images + explicit unanswerable abstention examples only |

### Primary Owned Training Sources
- Owned images with captions, grounded Q&A and unanswerable cases

---

## 2. Workspace Layout (Isolated to `symon-describe`)

```text
SymonStack/
├── docs/symon-describe.md
├── scripts/symon-describe/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-describe/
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
bash scripts/symon-describe/01_preflight.sh
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-describe/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon-describe/02_prepare_data.sh
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon-describe/03_train.sh check   # safe offline verification
bash scripts/symon-describe/03_train.sh smoke                             # short verified run + held-out eval + core export
bash scripts/symon-describe/03_train.sh run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-describe/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-describe/exports/`:

```bash
bash scripts/symon-describe/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon-describe/05_commission.sh
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Describe** (`symon-describe`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
