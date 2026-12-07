# Track 12 · Direct Preference Optimization (DPO) (`learn_by_interaction/dpo_align_322m/`)

Status: **`[Planned]`**

Align `sft_chat_322m` on `(prompt, chosen, rejected)` pairs from your live teaching sessions (`sessions/interactions.jsonl`) + UltraFeedback.

- **Recommended Final Checkpoint:** `learn_by_interaction/dpo_align_322m/checkpoints/best.pt` (`margin > +0.5`, `acc > 65%`)
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash learn_by_interaction/dpo_align_322m/run.sh`
