# Symon-322M-Instruct (`symon-322m-instruct`) — Build, Training & Commissioning Guide

> **Model Status:** `active_local`  
> **Engine:** `training/engines/transformer_torch/`  
> **Live WebUI Monitor:** `/portal/models/symon-322m-instruct/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-322m-instruct` |
| **Core Architecture** | Compact dense causal LM (RoPE + GQA + SwiGLU + QK-Norm) |
| **Closest Reference** | Symon First-Party 322M Compact Causal LM (RoPE + GQA + QK-Norm) |
| **Shared Engine** | `training/engines/transformer_torch/` |
| **Context Stage** | 1k (4k planned in symon-322m-instruct/labs/long_context) |
| **Post-Training RL / Alignment** | Planned (symon-322m-instruct/align/dpo) |
| **RTX 5070 Ti Serve Fit** | 258 MiB VRAM / CPU (llama-server Q8_0/Q4_K_M) |
| **RTX 5070 Ti Trainability** | Full pretrain + Chat SFT from scratch on 1x RTX 5070 Ti |
| **Estimated Commercial Time** | ~2 days on 1x 5070 Ti (~36-45h base pretrain + ~2h SFT) |
| **Estimated Disk Footprint** | 713 MB BF16 best.pt / ~200-329 MB GGUF (3.7 GB w/ optimizer latest.pt) |

### Primary Training Sources
- FineWeb-Edu (4.70B tok, 36k base) + oasst2 & aya Apache-2.0 split (24,384 train / 1,277 val)

---

## 2. Workspace Layout (Isolated to `symon-322m-instruct`)

```text
SymonStack/
├── docs/symon-322m-instruct.md
├── scripts/symon-322m-instruct/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-322m-instruct/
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
Switch to AMD-only X11 compute mode (`sudo gpu-compute compute --restart`) when maximizing NVIDIA 16 GB VRAM headroom, then verify CUDA, disk space, and `training/engines/transformer_torch/`:

```bash
bash scripts/symon_model_ops.sh symon-322m-instruct preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-322m-instruct/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-322m-instruct prepare
```

### Step 3 — Launch Training (CLI / Detached Shell Only)
Training launches stay in the terminal / `systemd` while the WebUI acts purely as a live monitor:

```bash
bash scripts/symon_model_ops.sh symon-322m-instruct train sft-smoke    # 100-step verification
bash scripts/symon_model_ops.sh symon-322m-instruct train pretrain-10k # desktop-safe FineWeb pretrain
bash scripts/symon_model_ops.sh symon-322m-instruct train sft-7h       # commercial Apache-2.0 Chat SFT
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-322m-instruct/` (or `http://127.0.0.1:8000/portal/models/symon-322m-instruct/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-322m-instruct export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-322m-instruct commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-322M-Instruct** (`symon-322m-instruct`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
