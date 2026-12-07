# Track 4 · TinyStories 322M (`learn_by_bin/tinystories_322m/`)

Status: **`[In Progress]`** — 322.1M Transformer trained on `474.0M` GPT-2 BPE `uint16` tokens (`data/{train,val}.bin`).
- **Smoke test (100 steps):** `bash learn_by_bin/tinystories_322m/run_smoke.sh` (caught step-55 phase transition, `val_loss 4.1787`)
- **Full 2,000-step resume:** `bash learn_by_bin/tinystories_322m/run_2k.sh` (target `val_loss ≤ 2.10`)
- **Sample:** `bash learn_by_bin/tinystories_322m/sample.sh` (`0.65 GB` VRAM, `~52.8 tok/s`)
