# Symon-14B-Coder (`symon-14b-coder`) — Build, Training & Commissioning Guide

> **Model Status:** `engine_ready`  
> **Engine:** `training/engines/transformer_torch/`  
> **Live WebUI Monitor:** `/portal/models/symon-14b-coder/`  
> **Admin Activation Tab:** `/administration/models/`

---

## 1. Architecture & Target Specification

| Property | Value |
| --- | --- |
| **Model ID** | `symon-14b-coder` |
| **Core Architecture** | Code completion (FIM) & repo debugging agent |
| **Closest Reference** | Symon First-Party Code & FIM Transformer (14B Unit-Test RL) |
| **Shared Engine** | `training/engines/transformer_torch/` |
| **Context Stage** | 32k-128k |
| **Post-Training RL / Alignment** | Unit-test pass/fail RL |
| **RTX 5070 Ti Serve Fit** | ~9-11 GB VRAM (Q4_K_M) |
| **RTX 5070 Ti Trainability** | LoRA / FIM SFT on Symon-14B trunk only (scratch requires cluster) |
| **Estimated Commercial Time** | ~2-4 weeks cluster scratch on 512-1024x H100 (zero external base weights) |
| **Estimated Disk Footprint** | ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M |

### Primary Training Sources
- OSS repos (FIM spans) + git commits + stack traces + docs + unit tests

---

## 2. Workspace Layout (Isolated to `symon-14b-coder`)

```text
SymonStack/
├── docs/symon-14b-coder.md
├── scripts/symon-14b-coder/
│   ├── 01_preflight.sh
│   ├── 02_prepare_data.sh
│   ├── 03_train.sh
│   ├── 04_export_and_verify.sh
│   └── 05_commission.sh
└── training/symon-14b-coder/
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
bash scripts/symon_model_ops.sh symon-14b-coder preflight
```

### Step 2 — Prepare Data & Isolated Directories
Creates/verifies `training/symon-14b-coder/{data,checkpoints,runs,exports}` and validates staged training sources:

```bash
bash scripts/symon_model_ops.sh symon-14b-coder prepare
```

### Step 3 — Run Any Rung in the `symon-coder-a -> symon-14b-coder` Ladder
Every progressive 100% first-party Symon-Coder rung is defined in `training/symon-14b-coder/ladder.json` and runnable directly via `scripts/training/symon-14b-coder-ladder/run_rung.sh` (or its named script):

| Rung | Params | Hardware | Named Script |
| :--- | ---: | :--- | :--- |
| `symon-coder-a` | `322.1M` | `1x RTX 5070 Ti` (4K SFT + DPO) | `bash scripts/training/symon-14b-coder-ladder/run_coder_a.sh` |
| `symon-coder-b` | `322.1M` | `1x RTX 5070 Ti` (FIM + Unit-Test RL) | `bash scripts/training/symon-14b-coder-ladder/run_coder_b.sh` |
| `symon-coder-c` | `559.9M` | `1x RTX 5070 Ti` (Scratch Dense 4K) | `bash scripts/training/symon-14b-coder-ladder/run_coder_c.sh` |
| `symon-coder-d` | `1.16B` | `1x RTX 5070 Ti + 94 GiB RAM` (8K CPU-AdamW) | `bash scripts/training/symon-14b-coder-ladder/run_coder_d.sh` |
| `symon-coder-e` | `2.96B` | `4x 48GB / 2x H100 FSDP` (16K) | `bash scripts/training/symon-14b-coder-ladder/run_coder_e.sh` |
| `symon-coder-f` | `6.93B` | `8x H100 FSDP` (32K) | `bash scripts/training/symon-14b-coder-ladder/run_coder_f.sh` |
| `symon-14b-coder` | `14.04B` | `Multi-Node H100 FSDP` (32K FIM+RL) | `bash scripts/training/symon-14b-coder-ladder/run_symon_14b_coder.sh` |

```bash
bash scripts/symon_model_ops.sh symon-14b-coder train check        # verify all 7 rungs + FIM & unit-test verifier
bash scripts/training/symon-14b-coder-ladder/run_coder_b.sh fim-rl    # start Rung B (322M FIM + Unit-Test RL)
bash scripts/symon_watchdog_launch.sh --pipeline coder_ladder_local_v1  # auto-chain Rungs B -> C -> D
```

Monitor live step counters, loss curves, sample outputs, logs, and NVIDIA GPU thermals/power/VRAM at:
- **Per-Model Monitor:** `https://symoneural.com/portal/models/symon-14b-coder/` (or `http://127.0.0.1:8000/portal/models/symon-14b-coder/`)
- **Admin Overview Monitor:** `/administration/training/`

### Step 4 — Export & Verification
Validate exported HuggingFace/GGUF artifacts and smoke/holdout checks before commissioning:

```bash
bash scripts/symon_model_ops.sh symon-14b-coder export
```

---

## 4. Commissioning & Activation

Run the commissioning verification checklist:

```bash
bash scripts/symon_model_ops.sh symon-14b-coder commission
```

Once verified:
1. Open **Administration -> Models** (`/administration/models/`).
2. Click **Enable** on **Symon-14B-Coder** (`symon-14b-coder`) and add a commissioning note (e.g., held-out eval + export SHA).
3. Verify the activation record appears in the Model Activation Audit History table.
4. Keep MinIO synced (`bash training/sync_artifacts.sh push` / `verify`) if persisting new checkpoints.
