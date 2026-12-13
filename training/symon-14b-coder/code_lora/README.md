# Track 8 · Code & Fill-in-the-Middle LoRA (`training/symon-14b-coder/code_lora/`)

Status: **`[Planned]`**

Adapt `Symon-14B-Coder` / `322M` on clean Python/repo codebases using LoRA (`r=16`, `~5 GB` VRAM) + Fill-in-the-Middle (FIM) spans.

- **Recommended Final Checkpoint:** `training/symon-14b-coder/code_lora/checkpoints/adapter_best.pt` + merged `best.pt`
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash training/symon-14b-coder/code_lora/run.sh`
