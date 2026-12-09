# SymonStack — Per-Category File Inventory

Generated from physical files on disk under `/home/google/SymonStack` (excluding `.git/`, `.venv/`, `node_modules/`, `portal/web/dist/`, `.deploy-backup/`, `engine/cpp/{src,build}/`, `engine/api/data/` runtime DBs/private logs, `engine/storage/minio-data/` live MinIO backing store, and `.agents/`).
Return to the front door: [PROJECT-MAP.md](../../PROJECT-MAP.md).

## 1. Project Root Entry Points & Docs (7 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [.gitignore](../../.gitignore) | 1.2 KiB |  |
| [Makefile](../../Makefile) | 5.5 KiB |  |
| [PORTS.md](../../PORTS.md) | 1.9 KiB |  |
| [PROJECT-MAP.md](../../PROJECT-MAP.md) | 52.1 KiB |  |
| [README.md](../../README.md) | 4.9 KiB |  |
| [SymonStack.code-workspace](../../SymonStack.code-workspace) | 176 B |  |
| [requirements.txt](../../requirements.txt) | 1.1 KiB |  |

## 2. SymonTraining — Core, Docs & Receipts (29 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [SymonTraining/.gitignore](../../SymonTraining/.gitignore) | 520 B |  |
| [SymonTraining/Makefile](../../SymonTraining/Makefile) | 4.0 KiB |  |
| [SymonTraining/README.md](../../SymonTraining/README.md) | 3.6 KiB |  |
| [SymonTraining/docs/CHECKPOINTS_PT_GUIDE.md](../../SymonTraining/docs/CHECKPOINTS_PT_GUIDE.md) | 8.6 KiB |  |
| [SymonTraining/docs/FILE-INVENTORY.md](../../SymonTraining/docs/FILE-INVENTORY.md) | 39.0 KiB |  |
| [SymonTraining/docs/HANDOFF.md](../../SymonTraining/docs/HANDOFF.md) | 17.1 KiB |  |
| [SymonTraining/docs/LLM_Roadmap_Guide.pdf](../../SymonTraining/docs/LLM_Roadmap_Guide.pdf) | 124.8 KiB |  |
| [SymonTraining/docs/PROJECT_ASSESSMENT.md](../../SymonTraining/docs/PROJECT_ASSESSMENT.md) | 5.7 KiB |  |
| [SymonTraining/docs/ROADMAP_CHECKLIST.md](../../SymonTraining/docs/ROADMAP_CHECKLIST.md) | 11.7 KiB |  |
| [SymonTraining/docs/Transformer_Visual_Reference_Guide.md](../../SymonTraining/docs/Transformer_Visual_Reference_Guide.md) | 18.2 KiB |  |
| [SymonTraining/docs/Transformer_Visual_Reference_Guide.pdf](../../SymonTraining/docs/Transformer_Visual_Reference_Guide.pdf) | 184.3 KiB |  |
| [SymonTraining/docs/build_roadmap_pdf.py](../../SymonTraining/docs/build_roadmap_pdf.py) | 33.5 KiB |  |
| [SymonTraining/docs/build_visual_guide_pdf.py](../../SymonTraining/docs/build_visual_guide_pdf.py) | 89.6 KiB |  |
| [SymonTraining/docs/create.md](../../SymonTraining/docs/create.md) | 8.2 KiB |  |
| [SymonTraining/docs/evidence.md](../../SymonTraining/docs/evidence.md) | 10.0 KiB |  |
| [SymonTraining/docs/receipts/2026-12-08-reconciliation.md](../../SymonTraining/docs/receipts/2026-12-08-reconciliation.md) | 7.5 KiB |  |
| [SymonTraining/docs/receipts/2026-12-08-test-receipt.md](../../SymonTraining/docs/receipts/2026-12-08-test-receipt.md) | 4.0 KiB |  |
| [SymonTraining/docs/receipts/2026-12-09-chat-connector-grounding-receipt.md](../../SymonTraining/docs/receipts/2026-12-09-chat-connector-grounding-receipt.md) | 7.2 KiB | Sanitized receipt for connector grounding, anti-hallucination, and 2-turn evaluation |
| [SymonTraining/docs/receipts/2026-12-09-checkpoint-backup-receipt.md](../../SymonTraining/docs/receipts/2026-12-09-checkpoint-backup-receipt.md) | 15.0 KiB |  |
| [SymonTraining/docs/receipts/2026-12-09-commercial-readiness-eval.json](../../SymonTraining/docs/receipts/2026-12-09-commercial-readiness-eval.json) | 52.2 KiB |  |
| [SymonTraining/docs/receipts/2026-12-09-design-live-readiness-receipt.md](../../SymonTraining/docs/receipts/2026-12-09-design-live-readiness-receipt.md) | 11.0 KiB | Sanitized verification receipt for tested SHA 1ae310a |
| [SymonTraining/docs/receipts/2026-12-09-layout-consolidation.md](../../SymonTraining/docs/receipts/2026-12-09-layout-consolidation.md) | 9.7 KiB |  |
| [SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md](../../SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md) | 9.3 KiB |  |
| [SymonTraining/docs/receipts/2026-12-09-sft-baseline-receipt.md](../../SymonTraining/docs/receipts/2026-12-09-sft-baseline-receipt.md) | 5.8 KiB |  |
| [SymonTraining/docs/theory.md](../../SymonTraining/docs/theory.md) | 10.2 KiB |  |
| [SymonTraining/hwinfo.txt](../../SymonTraining/hwinfo.txt) | 5.2 KiB |  |
| [SymonTraining/requirements.txt](../../SymonTraining/requirements.txt) | 167 B |  |
| [SymonTraining/sync_artifacts.sh](../../SymonTraining/sync_artifacts.sh) | 12.3 KiB |  |
| [SymonTraining/test_all.py](../../SymonTraining/test_all.py) | 16.4 KiB |  |

## 3. SymonTraining — learn_by_bin (FineWeb 36k, TinyStories, Planned) (48 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [SymonTraining/learn_by_bin/README.md](../../SymonTraining/learn_by_bin/README.md) | 2.0 KiB |  |
| [SymonTraining/learn_by_bin/config_322m.py](../../SymonTraining/learn_by_bin/config_322m.py) | 3.6 KiB |  |
| [SymonTraining/learn_by_bin/env.sh](../../SymonTraining/learn_by_bin/env.sh) | 3.2 KiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/README.md](../../SymonTraining/learn_by_bin/fineweb_322m/README.md) | 866 B |  |
| [SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt](../../SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt) | 712.7 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_bin/fineweb_322m/checkpoints/latest.pt](../../SymonTraining/learn_by_bin/fineweb_322m/checkpoints/latest.pt) | 3.6 GiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_bin/fineweb_322m/checkpoints/run_summary.json](../../SymonTraining/learn_by_bin/fineweb_322m/checkpoints/run_summary.json) | 1.6 KiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/data/meta.json](../../SymonTraining/learn_by_bin/fineweb_322m/data/meta.json) | 246 B |  |
| [SymonTraining/learn_by_bin/fineweb_322m/data/train.bin](../../SymonTraining/learn_by_bin/fineweb_322m/data/train.bin) | 4.7 GiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_bin/fineweb_322m/data/val.bin](../../SymonTraining/learn_by_bin/fineweb_322m/data/val.bin) | 9.5 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_bin/fineweb_322m/run_10k.sh](../../SymonTraining/learn_by_bin/fineweb_322m/run_10k.sh) | 991 B |  |
| [SymonTraining/learn_by_bin/fineweb_322m/run_14k.sh](../../SymonTraining/learn_by_bin/fineweb_322m/run_14k.sh) | 991 B |  |
| [SymonTraining/learn_by_bin/fineweb_322m/run_15k.sh](../../SymonTraining/learn_by_bin/fineweb_322m/run_15k.sh) | 991 B |  |
| [SymonTraining/learn_by_bin/fineweb_322m/run_8k.sh](../../SymonTraining/learn_by_bin/fineweb_322m/run_8k.sh) | 1002 B |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796549256.symon.240225.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796549256.symon.240225.0) | 2.2 MiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796589300.symon.15888.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796589300.symon.15888.0) | 353.1 KiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796595870.symon.97599.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796595870.symon.97599.0) | 2.7 MiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796675066.symon.10322.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796675066.symon.10322.0) | 13.3 KiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796675433.symon.15810.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796675433.symon.15810.0) | 315.6 KiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796679771.symon.19655.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796679771.symon.19655.0) | 3.2 MiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796724192.symon.65364.0](../../SymonTraining/learn_by_bin/fineweb_322m/runs/events.out.tfevents.1796724192.symon.65364.0) | 2.5 MiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log](../../SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log) | 814.1 KiB |  |
| [SymonTraining/learn_by_bin/fineweb_322m/sample.sh](../../SymonTraining/learn_by_bin/fineweb_322m/sample.sh) | 301 B |  |
| [SymonTraining/learn_by_bin/gpu_compute_mode.sh](../../SymonTraining/learn_by_bin/gpu_compute_mode.sh) | 3.4 KiB |  |
| [SymonTraining/learn_by_bin/long_context_322m/README.md](../../SymonTraining/learn_by_bin/long_context_322m/README.md) | 519 B |  |
| [SymonTraining/learn_by_bin/long_context_322m/checklist.md](../../SymonTraining/learn_by_bin/long_context_322m/checklist.md) | 574 B |  |
| [SymonTraining/learn_by_bin/long_context_322m/run.sh](../../SymonTraining/learn_by_bin/long_context_322m/run.sh) | 664 B |  |
| [SymonTraining/learn_by_bin/moe_sparse_600m/README.md](../../SymonTraining/learn_by_bin/moe_sparse_600m/README.md) | 538 B |  |
| [SymonTraining/learn_by_bin/moe_sparse_600m/checklist.md](../../SymonTraining/learn_by_bin/moe_sparse_600m/checklist.md) | 563 B |  |
| [SymonTraining/learn_by_bin/moe_sparse_600m/run.sh](../../SymonTraining/learn_by_bin/moe_sparse_600m/run.sh) | 676 B |  |
| [SymonTraining/learn_by_bin/prepare_shards.py](../../SymonTraining/learn_by_bin/prepare_shards.py) | 7.2 KiB |  |
| [SymonTraining/learn_by_bin/requirements.txt](../../SymonTraining/learn_by_bin/requirements.txt) | 167 B |  |
| [SymonTraining/learn_by_bin/sample_bin.py](../../SymonTraining/learn_by_bin/sample_bin.py) | 8.1 KiB |  |
| [SymonTraining/learn_by_bin/test_sanity.py](../../SymonTraining/learn_by_bin/test_sanity.py) | 12.6 KiB |  |
| [SymonTraining/learn_by_bin/tinystories_322m/README.md](../../SymonTraining/learn_by_bin/tinystories_322m/README.md) | 521 B |  |
| [SymonTraining/learn_by_bin/tinystories_322m/checkpoints/best.pt](../../SymonTraining/learn_by_bin/tinystories_322m/checkpoints/best.pt) | 712.7 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_bin/tinystories_322m/checkpoints/latest.pt](../../SymonTraining/learn_by_bin/tinystories_322m/checkpoints/latest.pt) | 3.6 GiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_bin/tinystories_322m/checkpoints/run_summary.json](../../SymonTraining/learn_by_bin/tinystories_322m/checkpoints/run_summary.json) | 128 B |  |
| [SymonTraining/learn_by_bin/tinystories_322m/data/meta.json](../../SymonTraining/learn_by_bin/tinystories_322m/data/meta.json) | 247 B |  |
| [SymonTraining/learn_by_bin/tinystories_322m/data/train.bin](../../SymonTraining/learn_by_bin/tinystories_322m/data/train.bin) | 904.1 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_bin/tinystories_322m/data/val.bin](../../SymonTraining/learn_by_bin/tinystories_322m/data/val.bin) | 9.1 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_bin/tinystories_322m/run_2k.sh](../../SymonTraining/learn_by_bin/tinystories_322m/run_2k.sh) | 765 B |  |
| [SymonTraining/learn_by_bin/tinystories_322m/run_smoke.sh](../../SymonTraining/learn_by_bin/tinystories_322m/run_smoke.sh) | 726 B |  |
| [SymonTraining/learn_by_bin/tinystories_322m/runs/events.out.tfevents.1796546457.symon.157556.0](../../SymonTraining/learn_by_bin/tinystories_322m/runs/events.out.tfevents.1796546457.symon.157556.0) | 7.7 KiB |  |
| [SymonTraining/learn_by_bin/tinystories_322m/runs/events.out.tfevents.1796546694.symon.161328.0](../../SymonTraining/learn_by_bin/tinystories_322m/runs/events.out.tfevents.1796546694.symon.161328.0) | 30.6 KiB |  |
| [SymonTraining/learn_by_bin/tinystories_322m/sample.sh](../../SymonTraining/learn_by_bin/tinystories_322m/sample.sh) | 277 B |  |
| [SymonTraining/learn_by_bin/train_bin.py](../../SymonTraining/learn_by_bin/train_bin.py) | 32.4 KiB |  |
| [SymonTraining/learn_by_bin/transformer_322m.py](../../SymonTraining/learn_by_bin/transformer_322m.py) | 18.2 KiB |  |

## 4. SymonTraining — learn_by_interaction (Chat SFT, Repro-36k, Live Teach, DPO) (52 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [SymonTraining/learn_by_interaction/README.md](../../SymonTraining/learn_by_interaction/README.md) | 2.6 KiB |  |
| [SymonTraining/learn_by_interaction/capacity_monitor.py](../../SymonTraining/learn_by_interaction/capacity_monitor.py) | 4.5 KiB |  |
| [SymonTraining/learn_by_interaction/checkpoints/best.pt](../../SymonTraining/learn_by_interaction/checkpoints/best.pt) | 712.7 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_interaction/checkpoints/latest.pt](../../SymonTraining/learn_by_interaction/checkpoints/latest.pt) | 1.2 GiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_interaction/config_322m.py](../../SymonTraining/learn_by_interaction/config_322m.py) | 3.6 KiB |  |
| [SymonTraining/learn_by_interaction/dpo_align_322m/README.md](../../SymonTraining/learn_by_interaction/dpo_align_322m/README.md) | 558 B |  |
| [SymonTraining/learn_by_interaction/dpo_align_322m/checklist.md](../../SymonTraining/learn_by_interaction/dpo_align_322m/checklist.md) | 580 B |  |
| [SymonTraining/learn_by_interaction/dpo_align_322m/run.sh](../../SymonTraining/learn_by_interaction/dpo_align_322m/run.sh) | 676 B |  |
| [SymonTraining/learn_by_interaction/env.sh](../../SymonTraining/learn_by_interaction/env.sh) | 3.2 KiB |  |
| [SymonTraining/learn_by_interaction/live_teach.py](../../SymonTraining/learn_by_interaction/live_teach.py) | 18.6 KiB |  |
| [SymonTraining/learn_by_interaction/modalities/README.md](../../SymonTraining/learn_by_interaction/modalities/README.md) | 1.9 KiB |  |
| [SymonTraining/learn_by_interaction/modalities/__init__.py](../../SymonTraining/learn_by_interaction/modalities/__init__.py) | 357 B |  |
| [SymonTraining/learn_by_interaction/modalities/telemetry.py](../../SymonTraining/learn_by_interaction/modalities/telemetry.py) | 4.9 KiB |  |
| [SymonTraining/learn_by_interaction/modalities/vision.py](../../SymonTraining/learn_by_interaction/modalities/vision.py) | 6.0 KiB |  |
| [SymonTraining/learn_by_interaction/modalities/voice.py](../../SymonTraining/learn_by_interaction/modalities/voice.py) | 8.5 KiB |  |
| [SymonTraining/learn_by_interaction/requirements.txt](../../SymonTraining/learn_by_interaction/requirements.txt) | 167 B |  |
| [SymonTraining/learn_by_interaction/run_live_teach.sh](../../SymonTraining/learn_by_interaction/run_live_teach.sh) | 310 B |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/README.md](../../SymonTraining/learn_by_interaction/sft_chat_322m/README.md) | 508 B |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md](../../SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md) | 3.8 KiB |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/checklist.md](../../SymonTraining/learn_by_interaction/sft_chat_322m/checklist.md) | 547 B |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/best.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/best.pt) | 712.7 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/latest.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/latest.pt) | 3.6 GiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/run_summary.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/run_summary.json) | 206 B |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/RELOCATED-PATHS.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/RELOCATED-PATHS.json) | 2.1 KiB | Relocation sidecar for historical repro-36k paths (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-00000-of-00003-a3ecf92756993583.parquet](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-00000-of-00003-a3ecf92756993583.parquet) | 232.7 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-00001-of-00003-0a1804bcb6ae68c6.parquet](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-00001-of-00003-0a1804bcb6ae68c6.parquet) | 232.6 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-00002-of-00003-ee46ed25cfae92c6.parquet](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-00002-of-00003-ee46ed25cfae92c6.parquet) | 232.8 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards_manifest.in-project.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards_manifest.in-project.json) | 1.4 KiB | Runnable offline in-project shard manifest (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards_manifest.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards_manifest.json) | 1.4 KiB | Frozen UltraChat 8049631 split/manifest (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json) | 15.3 MiB | Frozen UltraChat 8049631 split/manifest (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.sha256](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.sha256) | 114 B | Frozen UltraChat 8049631 split/manifest (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/data/sft_cache.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/data/sft_cache.pt) | 4.3 MiB |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py](../../SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py) | 12.0 KiB |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/run.sh](../../SymonTraining/learn_by_interaction/sft_chat_322m/run.sh) | 1.2 KiB |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/run_2day_pipeline.sh](../../SymonTraining/learn_by_interaction/sft_chat_322m/run_2day_pipeline.sh) | 2.5 KiB |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/run_overnight_chat.sh](../../SymonTraining/learn_by_interaction/sft_chat_322m/run_overnight_chat.sh) | 1.4 KiB |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/run_sft_full.sh](../../SymonTraining/learn_by_interaction/sft_chat_322m/run_sft_full.sh) | 594 B |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/run_smoke.sh](../../SymonTraining/learn_by_interaction/sft_chat_322m/run_smoke.sh) | 534 B |  |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt) | 712.7 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/latest.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/latest.pt) | 3.6 GiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/run_summary.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/run_summary.json) | 207 B | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/manifest.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/manifest.json) | 3.7 KiB | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/result.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/result.json) | 436 B | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/training.log](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/training.log) | 7.6 KiB | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/best.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/best.pt) | 712.7 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/latest.pt](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/latest.pt) | 3.6 GiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/run_summary.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/run_summary.json) | 207 B | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/manifest.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/manifest.json) | 3.7 KiB | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/result.json](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/result.json) | 436 B | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/training.log](../../SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/training.log) | 7.6 KiB | Reproducible 36k->SFT baseline evidence (gitignored) |
| [SymonTraining/learn_by_interaction/sft_chat_322m/train_sft.py](../../SymonTraining/learn_by_interaction/sft_chat_322m/train_sft.py) | 21.9 KiB |  |
| [SymonTraining/learn_by_interaction/transformer_322m.py](../../SymonTraining/learn_by_interaction/transformer_322m.py) | 18.2 KiB |  |

## 5. SymonTraining — learn_by_docs & learn_by_code (30 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [SymonTraining/learn_by_code/README.md](../../SymonTraining/learn_by_code/README.md) | 1000 B |  |
| [SymonTraining/learn_by_code/code_lora_322m/README.md](../../SymonTraining/learn_by_code/code_lora_322m/README.md) | 496 B |  |
| [SymonTraining/learn_by_code/code_lora_322m/checklist.md](../../SymonTraining/learn_by_code/code_lora_322m/checklist.md) | 550 B |  |
| [SymonTraining/learn_by_code/code_lora_322m/run.sh](../../SymonTraining/learn_by_code/code_lora_322m/run.sh) | 639 B |  |
| [SymonTraining/learn_by_code/config_322m.py](../../SymonTraining/learn_by_code/config_322m.py) | 3.6 KiB |  |
| [SymonTraining/learn_by_code/env.sh](../../SymonTraining/learn_by_code/env.sh) | 3.2 KiB |  |
| [SymonTraining/learn_by_code/reasoning_grpo_322m/README.md](../../SymonTraining/learn_by_code/reasoning_grpo_322m/README.md) | 545 B |  |
| [SymonTraining/learn_by_code/reasoning_grpo_322m/checklist.md](../../SymonTraining/learn_by_code/reasoning_grpo_322m/checklist.md) | 536 B |  |
| [SymonTraining/learn_by_code/reasoning_grpo_322m/run.sh](../../SymonTraining/learn_by_code/reasoning_grpo_322m/run.sh) | 657 B |  |
| [SymonTraining/learn_by_code/requirements.txt](../../SymonTraining/learn_by_code/requirements.txt) | 167 B |  |
| [SymonTraining/learn_by_code/transformer_322m.py](../../SymonTraining/learn_by_code/transformer_322m.py) | 18.2 KiB |  |
| [SymonTraining/learn_by_docs/README.md](../../SymonTraining/learn_by_docs/README.md) | 1.3 KiB |  |
| [SymonTraining/learn_by_docs/config_322m.py](../../SymonTraining/learn_by_docs/config_322m.py) | 3.6 KiB |  |
| [SymonTraining/learn_by_docs/custom_docs_lora/README.md](../../SymonTraining/learn_by_docs/custom_docs_lora/README.md) | 519 B |  |
| [SymonTraining/learn_by_docs/custom_docs_lora/checklist.md](../../SymonTraining/learn_by_docs/custom_docs_lora/checklist.md) | 552 B |  |
| [SymonTraining/learn_by_docs/custom_docs_lora/run.sh](../../SymonTraining/learn_by_docs/custom_docs_lora/run.sh) | 659 B |  |
| [SymonTraining/learn_by_docs/env.sh](../../SymonTraining/learn_by_docs/env.sh) | 3.2 KiB |  |
| [SymonTraining/learn_by_docs/requirements.txt](../../SymonTraining/learn_by_docs/requirements.txt) | 167 B |  |
| [SymonTraining/learn_by_docs/synthetic_textbooks/README.md](../../SymonTraining/learn_by_docs/synthetic_textbooks/README.md) | 504 B |  |
| [SymonTraining/learn_by_docs/synthetic_textbooks/checklist.md](../../SymonTraining/learn_by_docs/synthetic_textbooks/checklist.md) | 475 B |  |
| [SymonTraining/learn_by_docs/synthetic_textbooks/run.sh](../../SymonTraining/learn_by_docs/synthetic_textbooks/run.sh) | 626 B |  |
| [SymonTraining/learn_by_docs/tiny_shakespeare/README.md](../../SymonTraining/learn_by_docs/tiny_shakespeare/README.md) | 560 B |  |
| [SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/best.pt](../../SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/best.pt) | 41.0 MiB | Inference BF16 weights only (gitignored) |
| [SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/latest.pt](../../SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/latest.pt) | 41.0 MiB | Contains FP32 weights + optimizer state (gitignored) |
| [SymonTraining/learn_by_docs/tiny_shakespeare/data/tiny_shakespeare.txt](../../SymonTraining/learn_by_docs/tiny_shakespeare/data/tiny_shakespeare.txt) | 1.1 MiB |  |
| [SymonTraining/learn_by_docs/tiny_shakespeare/sample.py](../../SymonTraining/learn_by_docs/tiny_shakespeare/sample.py) | 3.6 KiB |  |
| [SymonTraining/learn_by_docs/tiny_shakespeare/sample.sh](../../SymonTraining/learn_by_docs/tiny_shakespeare/sample.sh) | 220 B |  |
| [SymonTraining/learn_by_docs/tiny_shakespeare/train.py](../../SymonTraining/learn_by_docs/tiny_shakespeare/train.py) | 20.4 KiB |  |
| [SymonTraining/learn_by_docs/tiny_shakespeare/train.sh](../../SymonTraining/learn_by_docs/tiny_shakespeare/train.sh) | 219 B |  |
| [SymonTraining/learn_by_docs/transformer_322m.py](../../SymonTraining/learn_by_docs/transformer_322m.py) | 18.2 KiB |  |

## 6. SymonTraining — deploy (HF & GGUF Exports, Local Serve) (23 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [SymonTraining/deploy/README.md](../../SymonTraining/deploy/README.md) | 1.5 KiB |  |
| [SymonTraining/deploy/config_322m.py](../../SymonTraining/deploy/config_322m.py) | 3.6 KiB |  |
| [SymonTraining/deploy/env.sh](../../SymonTraining/deploy/env.sh) | 3.2 KiB |  |
| [SymonTraining/deploy/export_hf_and_gguf.py](../../SymonTraining/deploy/export_hf_and_gguf.py) | 13.4 KiB |  |
| [SymonTraining/deploy/quant_serve_322m/README.md](../../SymonTraining/deploy/quant_serve_322m/README.md) | 562 B |  |
| [SymonTraining/deploy/quant_serve_322m/checklist.md](../../SymonTraining/deploy/quant_serve_322m/checklist.md) | 582 B |  |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/config.json](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/config.json) | 564 B |  |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/generation_config.json](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/generation_config.json) | 112 B |  |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/merges.txt](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/merges.txt) | 445.6 KiB |  |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/model.safetensors](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/model.safetensors) | 614.4 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/pytorch_model.bin](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/pytorch_model.bin) | 614.4 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/tokenizer.json](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/tokenizer.json) | 3.4 MiB |  |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/tokenizer_config.json](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/tokenizer_config.json) | 281 B |  |
| [SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/vocab.json](../../SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/vocab.json) | 877.6 KiB |  |
| [SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_f16.gguf](../../SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_f16.gguf) | 616.2 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q4_k_m.gguf](../../SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q4_k_m.gguf) | 196.6 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q8_0.gguf](../../SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q8_0.gguf) | 328.2 MiB | Large binary/dataset artifact (gitignored) |
| [SymonTraining/deploy/quant_serve_322m/run.sh](../../SymonTraining/deploy/quant_serve_322m/run.sh) | 683 B |  |
| [SymonTraining/deploy/requirements.txt](../../SymonTraining/deploy/requirements.txt) | 241 B |  |
| [SymonTraining/deploy/run_export.sh](../../SymonTraining/deploy/run_export.sh) | 285 B |  |
| [SymonTraining/deploy/run_serve.sh](../../SymonTraining/deploy/run_serve.sh) | 297 B |  |
| [SymonTraining/deploy/serve_api.py](../../SymonTraining/deploy/serve_api.py) | 6.6 KiB |  |
| [SymonTraining/deploy/transformer_322m.py](../../SymonTraining/deploy/transformer_322m.py) | 18.2 KiB |  |

## 7. engine/ (API :9100, C++ llama-server :9200, MinIO Storage :9000) (26 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [engine/api/PORT](../../engine/api/PORT) | 5 B |  |
| [engine/api/app.py](../../engine/api/app.py) | 61.0 KiB |  |
| [engine/api/config_322m.py](../../engine/api/config_322m.py) | 712 B |  |
| [engine/api/hooks/__init__.py](../../engine/api/hooks/__init__.py) | 60 B |  |
| [engine/api/hooks/auth_hook.py](../../engine/api/hooks/auth_hook.py) | 35.3 KiB |  |
| [engine/api/hooks/billing_hook.py](../../engine/api/hooks/billing_hook.py) | 25.6 KiB |  |
| [engine/api/hooks/chat_guard.py](../../engine/api/hooks/chat_guard.py) | 10.4 KiB | Native prompt formatting, stop sequences, and chunk-safe StreamingStopGuard |
| [engine/api/hooks/connector_hook.py](../../engine/api/hooks/connector_hook.py) | 25.8 KiB | Server-side session-scoped connector state & allowlisted read-only tool runner |
| [engine/api/hooks/cpp_hook.py](../../engine/api/hooks/cpp_hook.py) | 11.8 KiB |  |
| [engine/api/hooks/minio_hook.py](../../engine/api/hooks/minio_hook.py) | 2.9 KiB |  |
| [engine/api/hooks/model_hook.py](../../engine/api/hooks/model_hook.py) | 12.7 KiB |  |
| [engine/api/hooks/teach_hook.py](../../engine/api/hooks/teach_hook.py) | 4.9 KiB |  |
| [engine/api/hooks/telemetry_hook.py](../../engine/api/hooks/telemetry_hook.py) | 6.6 KiB |  |
| [engine/api/hooks/training_hook.py](../../engine/api/hooks/training_hook.py) | 26.7 KiB |  |
| [engine/api/requirements.txt](../../engine/api/requirements.txt) | 75 B |  |
| [engine/api/run_api.sh](../../engine/api/run_api.sh) | 761 B |  |
| [engine/api/set_password.py](../../engine/api/set_password.py) | 3.4 KiB |  |
| [engine/api/set_password.sh](../../engine/api/set_password.sh) | 483 B |  |
| [engine/api/stripe_setup.sh](../../engine/api/stripe_setup.sh) | 4.5 KiB |  |
| [engine/api/transformer_322m.py](../../engine/api/transformer_322m.py) | 8.1 KiB |  |
| [engine/cpp/PORT](../../engine/cpp/PORT) | 5 B |  |
| [engine/cpp/README.md](../../engine/cpp/README.md) | 966 B |  |
| [engine/cpp/build_llama_server.sh](../../engine/cpp/build_llama_server.sh) | 1.6 KiB |  |
| [engine/cpp/run_llama_server.sh](../../engine/cpp/run_llama_server.sh) | 1.8 KiB |  |
| [engine/storage/PORT](../../engine/storage/PORT) | 5 B |  |
| [engine/storage/README.md](../../engine/storage/README.md) | 3.1 KiB |  |

## 8. bridges/ (MCP Bridge :9300) (11 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [bridges/README.md](../../bridges/README.md) | 1.0 KiB |  |
| [bridges/symon-mcp/PORT](../../bridges/symon-mcp/PORT) | 5 B |  |
| [bridges/symon-mcp/hooks/__init__.py](../../bridges/symon-mcp/hooks/__init__.py) | 64 B |  |
| [bridges/symon-mcp/hooks/api_hook.py](../../bridges/symon-mcp/hooks/api_hook.py) | 2.9 KiB |  |
| [bridges/symon-mcp/hooks/cpp_hook.py](../../bridges/symon-mcp/hooks/cpp_hook.py) | 886 B |  |
| [bridges/symon-mcp/hooks/minio_hook.py](../../bridges/symon-mcp/hooks/minio_hook.py) | 2.5 KiB |  |
| [bridges/symon-mcp/http_server.py](../../bridges/symon-mcp/http_server.py) | 5.9 KiB |  |
| [bridges/symon-mcp/run_mcp_http.sh](../../bridges/symon-mcp/run_mcp_http.sh) | 648 B |  |
| [bridges/symon-mcp/run_mcp_stdio.sh](../../bridges/symon-mcp/run_mcp_stdio.sh) | 480 B |  |
| [bridges/symon-mcp/stdio_server.py](../../bridges/symon-mcp/stdio_server.py) | 1.1 KiB |  |
| [bridges/symon-mcp/tools.py](../../bridges/symon-mcp/tools.py) | 8.7 KiB |  |

## 9. portal/ (React + Flask :8000 & Fallback Server) (41 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [portal/PORT](../../portal/PORT) | 5 B |  |
| [portal/administration.html](../../portal/administration.html) | 18.1 KiB |  |
| [portal/caddy_symontraining.caddy](../../portal/caddy_symontraining.caddy) | 1.9 KiB |  |
| [portal/css/symon.css](../../portal/css/symon.css) | 23.0 KiB |  |
| [portal/flask_app.py](../../portal/flask_app.py) | 17.1 KiB |  |
| [portal/index.html](../../portal/index.html) | 23.6 KiB |  |
| [portal/js/admin_app.js](../../portal/js/admin_app.js) | 27.3 KiB |  |
| [portal/js/app.js](../../portal/js/app.js) | 30.1 KiB |  |
| [portal/js/chat_app.js](../../portal/js/chat_app.js) | 21.6 KiB |  |
| [portal/js/hooks/api_hook.js](../../portal/js/hooks/api_hook.js) | 6.5 KiB |  |
| [portal/js/hooks/mcp_hook.js](../../portal/js/hooks/mcp_hook.js) | 2.3 KiB |  |
| [portal/js/plugin_picker.js](../../portal/js/plugin_picker.js) | 4.4 KiB |  |
| [portal/landing.html](../../portal/landing.html) | 10.6 KiB |  |
| [portal/requirements-flask.txt](../../portal/requirements-flask.txt) | 35 B |  |
| [portal/run_portal.sh](../../portal/run_portal.sh) | 1.1 KiB |  |
| [portal/server.py](../../portal/server.py) | 11.9 KiB |  |
| [portal/symonchat.html](../../portal/symonchat.html) | 25.3 KiB |  |
| [portal/web/index.html](../../portal/web/index.html) | 365 B |  |
| [portal/web/package.json](../../portal/web/package.json) | 351 B |  |
| [portal/web/pnpm-lock.yaml](../../portal/web/pnpm-lock.yaml) | 34.9 KiB |  |
| [portal/web/src/App.jsx](../../portal/web/src/App.jsx) | 3.1 KiB |  |
| [portal/web/src/components/AppShell.jsx](../../portal/web/src/components/AppShell.jsx) | 4.2 KiB |  |
| [portal/web/src/components/ChatComposer.jsx](../../portal/web/src/components/ChatComposer.jsx) | 2.3 KiB |  |
| [portal/web/src/components/CreditsDialog.jsx](../../portal/web/src/components/CreditsDialog.jsx) | 2.9 KiB |  |
| [portal/web/src/components/HistoryDialog.jsx](../../portal/web/src/components/HistoryDialog.jsx) | 2.5 KiB |  |
| [portal/web/src/components/Icons.jsx](../../portal/web/src/components/Icons.jsx) | 6.3 KiB |  |
| [portal/web/src/components/PluginPickerDialog.jsx](../../portal/web/src/components/PluginPickerDialog.jsx) | 11.6 KiB |  |
| [portal/web/src/components/SiteDrawerNav.jsx](../../portal/web/src/components/SiteDrawerNav.jsx) | 2.7 KiB |  |
| [portal/web/src/components/TopBar.jsx](../../portal/web/src/components/TopBar.jsx) | 1.2 KiB |  |
| [portal/web/src/main.jsx](../../portal/web/src/main.jsx) | 277 B |  |
| [portal/web/src/nav/destinations.js](../../portal/web/src/nav/destinations.js) | 9.1 KiB |  |
| [portal/web/src/pages/AdministrationPage.jsx](../../portal/web/src/pages/AdministrationPage.jsx) | 39.0 KiB |  |
| [portal/web/src/pages/GalleryPage.jsx](../../portal/web/src/pages/GalleryPage.jsx) | 6.1 KiB | Dedicated bookmarkable Gallery page (retired Design Preview excluded) |
| [portal/web/src/pages/LandingPage.jsx](../../portal/web/src/pages/LandingPage.jsx) | 9.1 KiB |  |
| [portal/web/src/pages/LearnPage.jsx](../../portal/web/src/pages/LearnPage.jsx) | 13.1 KiB |  |
| [portal/web/src/pages/NotFoundPage.jsx](../../portal/web/src/pages/NotFoundPage.jsx) | 2.5 KiB |  |
| [portal/web/src/pages/PortalPage.jsx](../../portal/web/src/pages/PortalPage.jsx) | 33.4 KiB | Unified Apple-dark Portal: Commercial Readiness default + System + Advanced + MCP |
| [portal/web/src/pages/SymonChatPage.jsx](../../portal/web/src/pages/SymonChatPage.jsx) | 38.7 KiB |  |
| [portal/web/src/styles/apple-dark.css](../../portal/web/src/styles/apple-dark.css) | 38.5 KiB |  |
| [portal/web/src/styles/theme.css](../../portal/web/src/styles/theme.css) | 4.4 KiB |  |
| [portal/web/vite.config.js](../../portal/web/vite.config.js) | 230 B |  |

## 10. scripts/ & systemd/ (Stack Launchers, Deploy, Rollback, Preflight & Units) (9 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [scripts/deploy-react-flask.sh](../../scripts/deploy-react-flask.sh) | 17.4 KiB |  |
| [scripts/lib/preflight.sh](../../scripts/lib/preflight.sh) | 13.6 KiB |  |
| [scripts/ports.sh](../../scripts/ports.sh) | 2.2 KiB |  |
| [scripts/rollback-react-flask.sh](../../scripts/rollback-react-flask.sh) | 7.9 KiB |  |
| [scripts/snapshot-prior-release.sh](../../scripts/snapshot-prior-release.sh) | 3.2 KiB | Snapshots active prior release commit + live dist for true rollback |
| [scripts/start_stack.sh](../../scripts/start_stack.sh) | 2.2 KiB |  |
| [scripts/test-preflight.sh](../../scripts/test-preflight.sh) | 40.2 KiB |  |
| [systemd/symonstack.service](../../systemd/symonstack.service) | 625 B |  |
| [systemd/symonstack.service.d/react-flask.conf.template](../../systemd/symonstack.service.d/react-flask.conf.template) | 1.8 KiB |  |

## 11. tests/ (Stack E2E, Security, Billing & Repro SFT Tests) (20 files)

| Path (relative to repo root) | Size | Notes |
| :--- | ---: | :--- |
| [tests/_stub_api_runner.py](../../tests/_stub_api_runner.py) | 4.2 KiB |  |
| [tests/run_graphite_checks.sh](../../tests/run_graphite_checks.sh) | 1.0 KiB |  |
| [tests/test_admin_route_protection.py](../../tests/test_admin_route_protection.py) | 7.5 KiB |  |
| [tests/test_billing_and_metering.py](../../tests/test_billing_and_metering.py) | 12.4 KiB |  |
| [tests/test_chat_stop_and_no_guest.py](../../tests/test_chat_stop_and_no_guest.py) | 6.5 KiB | Unit tests for StreamingStopGuard split-chunk tags & anonymous 401/404 refusal |
| [tests/test_checkpoint_recovery.py](../../tests/test_checkpoint_recovery.py) | 16.9 KiB |  |
| [tests/test_connector_grounding_and_chat_guard.py](../../tests/test_connector_grounding_and_chat_guard.py) | 21.3 KiB | Unit & API tests for 4 connector fixture states, session isolation, and speaker/search guards |
| [tests/test_graphite_browser_checks.py](../../tests/test_graphite_browser_checks.py) | 43.5 KiB |  |
| [tests/test_guest_trial_limit.py](../../tests/test_guest_trial_limit.py) | 6.2 KiB |  |
| [tests/test_mcp_authorization.py](../../tests/test_mcp_authorization.py) | 9.6 KiB |  |
| [tests/test_pipeline_wrapper_interrupt_isolation.py](../../tests/test_pipeline_wrapper_interrupt_isolation.py) | 8.0 KiB |  |
| [tests/test_repro_sft.py](../../tests/test_repro_sft.py) | 9.4 KiB |  |
| [tests/test_reviewed_route_access.py](../../tests/test_reviewed_route_access.py) | 3.5 KiB |  |
| [tests/test_signin_parity.py](../../tests/test_signin_parity.py) | 11.2 KiB |  |
| [tests/test_site_navigation_and_minio.py](../../tests/test_site_navigation_and_minio.py) | 61.4 KiB |  |
| [tests/test_stream_progressive.py](../../tests/test_stream_progressive.py) | 6.8 KiB |  |
| [tests/test_stripe_sandbox_lifecycle.py](../../tests/test_stripe_sandbox_lifecycle.py) | 12.7 KiB |  |
| [tests/test_sync_artifacts_content_verify.py](../../tests/test_sync_artifacts_content_verify.py) | 11.5 KiB |  |
| [tests/test_train_bin_sigint.py](../../tests/test_train_bin_sigint.py) | 12.7 KiB |  |
| [tests/verify_stack.py](../../tests/verify_stack.py) | 26.6 KiB |  |
