# Track 7 · Sparse 8× Top-2 Mixture-of-Experts (~600M) (`training/symon-21b-a3.6b-pro/moe/`)

Status: **`[Planned]`**

Replace each block's dense MLP with `8` SwiGLU experts + Top-2 router (`~600M` total / `~220M` active) + load-balance aux loss.

- **Recommended Final Checkpoint:** `training/symon-21b-a3.6b-pro/moe/checkpoints/best.pt` (`val_loss ≤ 2.95`, balanced routing)
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash training/symon-21b-a3.6b-pro/moe/run.sh`
