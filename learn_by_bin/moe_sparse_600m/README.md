# Track 7 · Sparse 8× Top-2 Mixture-of-Experts (~600M) (`learn_by_bin/moe_sparse_600m/`)

Status: **`[Planned]`**

Replace each block's dense MLP with `8` SwiGLU experts + Top-2 router (`~600M` total / `~220M` active) + load-balance aux loss.

- **Recommended Final Checkpoint:** `learn_by_bin/moe_sparse_600m/checkpoints/best.pt` (`val_loss ≤ 2.95`, balanced routing)
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash learn_by_bin/moe_sparse_600m/run.sh`
