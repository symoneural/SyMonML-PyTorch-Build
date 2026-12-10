# Symon-Upscale (`symon-upscale`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Lineup:** Visual Systems · `IMAGE -> 2x IMAGE` · Wave `B / NEXT · ASAP #2` (ASAP Priority #2)  
> **Engine:** `training/engines/vision_cnn/`  
> **Shared Core Checkpoint:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`  
> **Live WebUI Monitor:** `/portal/models/symon-upscale/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification (REV 03)

| Property | Value |
| :--- | :--- |
| **Model ID** | `symon-upscale` |
| **Visual Job** | Increase resolution (low-resolution image -> 2x image) |
| **Input -> Output** | `IMAGE -> 2x IMAGE` |
| **Architecture Target** | 20-80M residual super-resolution CNN; deterministic first pass |
| **Closest Reference** | [Real-ESRGAN x2plus (2x super-resolution)](https://huggingface.co/ai-forever/Real-ESRGAN) *(reference weights not bundled)* |
| **Shared Engine** | `training/engines/vision_cnn/` |
| **Shared Core Weights** | `training/engines/vision_cnn/core/symon_vision_core.safetensors` |
| **Build Wave & Priority** | `B / NEXT · ASAP #2` · Priority #2 |
| **RTX 5070 Ti Serve Budget** | 2-5 GiB VRAM (probe budget, not measured) |
| **Weights on Disk (FP16/BF16)** | 40-160 MB FP16 / BF16 only |
| **Held-Out Proof Gate** | Compare with bicubic; reject changed serial numbers and fabricated texture |
| **Commercial Policy Guard** | High-res owned originals paired with deterministic blur/downsample; reject fabricated serial texture |

### Primary Owned Training Sources
- High-resolution originals paired with downsampled, compressed, and optically blurred inputs

---

## 2. Workspace Layout (Isolated to `symon-upscale`)

```text
SymonStack/
├── docs/symon-upscale.md
├── scripts/symon-upscale/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-upscale/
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
bash scripts/symon-upscale/01_preflight.sh
```

### Step 2 — Prepare Owned Data & Manifest
Creates `training/symon-upscale/{data,checkpoints,runs,exports}` and validates dataset provenance (`mvtec` strictly blocked):

```bash
bash scripts/symon-upscale/02_prepare_data.sh
```

### Step 3 — Train & Transfer Shared Symon Core (`.safetensors`)
Controlled engineering optimizations (no shortcuts): mixed-precision `BF16` autocast, `channels_last` NHWC layout on Conv2d layers, TF32 tensor cores, and shared core `.safetensors` reuse:

```bash
SYMON_TRAINING_DEVICE=cpu bash scripts/symon-upscale/03_train.sh check   # safe offline verification
bash scripts/symon-upscale/03_train.sh smoke                             # short verified run + held-out eval + core export
bash scripts/symon-upscale/03_train.sh run                               # full GPU BF16 run
```

Monitor live progress at:
- **Per-Model Monitor:** `/portal/models/symon-upscale/`
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Held-Out Evaluation & `.safetensors` Export
Runs held-out verification and audits BF16 `.safetensors` artifacts under `training/symon-upscale/exports/`:

```bash
bash scripts/symon-upscale/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

```bash
bash scripts/symon-upscale/05_commission.sh
```

Once held-out proof gates pass:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-Upscale** (`symon-upscale`) with a commissioning note recording held-out metrics & export SHA.
3. Sync persisted `.pt` / `.safetensors` checkpoints via `bash training/sync_artifacts.sh push`.
