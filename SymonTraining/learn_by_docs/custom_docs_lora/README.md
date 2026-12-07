# Track 2 · Custom Docs LoRA (.txt/.md Adaptation) (`learn_by_docs/custom_docs_lora/`)

Status: **`[Planned]`**

Freeze 322M base weights, train `< 15 MB` LoRA (`r=16`, `~5 GB` VRAM) directly on your own `.txt`/`.md` notes & manuals.

- **Recommended Final Checkpoint:** `learn_by_docs/custom_docs_lora/checkpoints/adapter_best.pt` + merged `best.pt`
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash learn_by_docs/custom_docs_lora/run.sh`
