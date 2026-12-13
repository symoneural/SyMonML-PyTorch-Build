# Track 11 · Full-Weight ChatML Instruction SFT (`training/symon-322m-instruct/sft/`)

Status: **`[Planned]`**

Transform base `symon-322m-instruct/pretrain` into a clean multi-turn ChatML assistant using assistant-only loss masking (`ignore_index=-100`).

- **Recommended Final Checkpoint:** `training/symon-322m-instruct/sft/checkpoints/best.pt`
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash training/symon-322m-instruct/sft/run.sh`
