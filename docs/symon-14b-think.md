# Symon-14B-Think (`symon-14b-think`) — Build, Training & Commissioning Guide

> **Model Status:** `planned_recipe`  
> **Engine:** `training/engines/transformer_torch/`  
> **Live WebUI Monitor:** `/portal/models/symon-14b-think/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-14b-think` |
| **Core Architecture** | Explicit <think> CoT reasoning dense LM |
| **Closest Reference** | [deepseek-ai/DeepSeek-R1-Distill-Qwen-14B](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-14B) |
| **Shared Engine** | `training/engines/transformer_torch/` |
| **Context Stage** | 32k-128k |
| **Post-Training RL / Alignment** | GRPO on math/code verifiers |
| **RTX 5070 Ti Serve Fit** | ~9-11 GB VRAM (Q4_K_M) |
| **RTX 5070 Ti Trainability** | LoRA / QLoRA + local GRPO |
| **Estimated Commercial Time** | ~days on 8-64x H100 from 14B base (~1+ month cluster from scratch) |
| **Estimated Disk Footprint** | ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M |

### Primary Training Sources
- 14B base + verified <think> math/code CoT trajectories + R1 distillation

---

## 2. Workspace Layout (Isolated to `symon-14b-think`)

```text
SymonStack/
├── docs/symon-14b-think.md
├── scripts/symon-14b-think/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-14b-think/
    ├── README.md
    ├── recipe.json
    ├── data/
    ├── checkpoints/
    ├── runs/
    └── exports/
```

---

## 3. Step-by-Step Build & Setup

### Step 1 — GPU, Engine & Environment Preflight
Switch to AMD-only X11 compute mode (`bash scripts/gpu_compute_mode.sh compute`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/transformer_torch/`:

```bash
bash scripts/symon-14b-think/01_preflight.sh
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-14b-think/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon-14b-think/02_prepare_data.sh
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon-14b-think/03_train.sh check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-14b-think/data/:
bash scripts/symon-14b-think/03_train.sh run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-14b-think/` (or `http://127.0.0.1:8000/portal/models/symon-14b-think/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon-14b-think/04_export_and_verify.sh
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon-14b-think/05_commission.sh
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-14B-Think** (`symon-14b-think`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
