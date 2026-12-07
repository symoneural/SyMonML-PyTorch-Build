# Track 6 · Long-Context Mid-Training (1k → 4k RoPE) (`learn_by_bin/long_context_322m/`)

Status: **`[Planned]`**

Extend `fineweb_322m/best.pt` from `1,024` to `4,096` tokens using RoPE `theta=100,000` (ABF/YaRN) + `--grad-ckpt`.

- **Recommended Final Checkpoint:** `learn_by_bin/long_context_322m/checkpoints/best.pt` (`4,096` ctx, `ppl ≤ 24`)
- **Checklist:** [`checklist.md`](checklist.md)
- **Local folders:** `data/` · `checkpoints/` · `runs/`
- **Launcher:** `bash learn_by_bin/long_context_322m/run.sh`
