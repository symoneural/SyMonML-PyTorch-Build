# Track 11 · Full-Weight ChatML Instruction SFT (`learn_by_interaction/sft_chat_322m/`)

Status: **`[Planned]`**

Transform base `fineweb_322m` into a clean multi-turn ChatML assistant using assistant-only loss masking (`ignore_index=-100`).

- **Recommended Final Checkpoint:** `learn_by_interaction/sft_chat_322m/checkpoints/best.pt`
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash learn_by_interaction/sft_chat_322m/run.sh`
