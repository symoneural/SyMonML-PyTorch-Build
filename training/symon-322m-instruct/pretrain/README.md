# Track 5 · FineWeb-Edu 322M (`training/symon-322m-instruct/pretrain/`)

Status: **`[97% Done]`** — 322.1M general-knowledge Transformer pretrained on `2.50B` GPT-2 BPE `uint16` tokens (`data/{train,val}.bin`).
- **Best saved checkpoint:** `checkpoints/best.pt` (`step 17,000`, **`val_loss = 3.0979`**, **`ppl = 22.15`**)
- **Swappable VRAM presets (all `--resume` seamlessly from `checkpoints/latest.pt`):**
  - `bash training/symon-322m-instruct/pretrain/run_15k.sh` (`mb=9 × 14`, `15.3 GiB`, **`~30.7k tok/s`**)
  - `bash training/symon-322m-instruct/pretrain/run_14k.sh` (`mb=8 × 16`, `14.4 GiB`, `~30.5k tok/s`)
  - `bash training/symon-322m-instruct/pretrain/run_10k.sh` (`mb=4 × 32`, `9.8 GiB`, `~27.7k tok/s`)
  - `bash training/symon-322m-instruct/pretrain/run_8k.sh` (`mb=16 × 8 --grad-ckpt`, `8.0 GiB`, `~24.4k tok/s`)
- **Sample:** `bash training/symon-322m-instruct/pretrain/sample.sh` (`0.65 GB` VRAM, `~54.5 tok/s`)
