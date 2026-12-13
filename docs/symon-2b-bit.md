# Symon-2B-Bit (`symon-2b-bit`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/bitnet_158/`  
> **Live WebUI Monitor:** `/portal/models/symon-2b-bit/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-2b-bit` |
| **Core Architecture** | Native 1.58-bit ternary {-1, 0, +1} causal LM |
| **Closest Reference** | Symon First-Party 1.58-Bit Ternary Transformer (BitLinear) |
| **Shared Engine** | `training/engines/bitnet_158/` |
| **Context Stage** | 4k |
| **Post-Training RL / Alignment** | DPO preference tuning |
| **RTX 5070 Ti Serve Fit** | < 1 GB VRAM (1.58-bit packed) |
| **RTX 5070 Ti Trainability** | Small 1.58-bit experiments or LoRA |
| **Estimated Commercial Time** | ~1-2 weeks cluster scratch on 64-128x H100 (local adapt strictly on Symon trunk) |
| **Estimated Disk Footprint** | ~4.0 GB BF16 / ~400-600 MB 1.58-bit |

### Primary Training Sources
- DCLM / FineWeb-Edu + math/synthetic text + SFT/DPO pairs

---

## 2. Workspace Layout (Isolated to `symon-2b-bit`)

```text
SymonStack/
├── docs/symon-2b-bit.md
├── scripts/symon-2b-bit/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-2b-bit/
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
Switch to AMD-only X11 compute mode (`sudo gpu-compute compute --restart`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/bitnet_158/`:

```bash
bash scripts/symon_model_ops.sh symon-2b-bit preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-2b-bit/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-2b-bit prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-2b-bit train check        # verify engine & staging
# Once dataset & base checkpoint are staged under training/symon-2b-bit/data/:
bash scripts/symon_model_ops.sh symon-2b-bit train run
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-2b-bit/` (or `http://127.0.0.1:8000/portal/models/symon-2b-bit/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-2b-bit export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-2b-bit commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-2B-Bit** (`symon-2b-bit`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
