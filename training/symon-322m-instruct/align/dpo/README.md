# Track 12 · Direct Preference Optimization (DPO) (`training/symon-322m-instruct/align/dpo/`)

Status: **`[Planned]`**

Align `symon-322m-instruct/sft` on `(prompt, chosen, rejected)` pairs from your live teaching sessions (`sessions/interactions.jsonl`) + UltraFeedback.

- **Recommended Final Checkpoint:** `training/symon-322m-instruct/align/dpo/checkpoints/best.pt` (`margin > +0.5`, `acc > 65%`)
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash training/symon-322m-instruct/align/dpo/run.sh`
