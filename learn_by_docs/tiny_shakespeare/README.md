# Track 1 · Tiny Transformer (`10.75M` · `learn_by_docs/tiny_shakespeare/`)

Status: **`[Done]`** — Self-contained 10.75M character-level Transformer (`6L, d=384, 6H, ctx=256, 65 chars`) trained on `data/tiny_shakespeare.txt` (`1.1 MB`).
- **Train:** `bash learn_by_docs/tiny_shakespeare/train.sh` (`~30s`, `~846k chars/s`, `1.60 GB` VRAM)
- **Sample:** `bash learn_by_docs/tiny_shakespeare/sample.sh` (`96.0 MB` VRAM — 17× smaller!)
- **Final Checkpoint:** `checkpoints/best.pt` (`41.0 MB`, `val_loss = 1.493` @ step `2,250`) & `checkpoints/latest.pt`
