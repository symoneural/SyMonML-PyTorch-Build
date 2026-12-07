# Learn By Docs (`learn_by_docs/`) — Raw `.txt` / `.md` Document Training

Scope: **Direct human-readable text & document training** — drop `.txt` or `.md` files straight into a track without needing a multi-GB `.bin` shard pipeline.

## Tracks Inside `learn_by_docs/`

| Track | Status | What It Does | Recommended Final Checkpoint |
| :--- | :---: | :--- | :--- |
| **[`tiny_shakespeare/`](tiny_shakespeare/README.md)** | `[Done]` | `10.75M` char-level Transformer trained on `tiny_shakespeare.txt` (`1.1 MB`, ~30s train, `96 MB` inference) | `learn_by_docs/tiny_shakespeare/checkpoints/best.pt` (`val_loss = 1.493`) |
| **[`custom_docs_lora/`](custom_docs_lora/README.md)** | `[Planned]` | Freeze `322M` base weights, train tiny `< 15 MB` LoRA adapters (`r=16`, `~5 GB` VRAM) directly on your own `.txt`/`.md` notes & manuals | `learn_by_docs/custom_docs_lora/checkpoints/adapter_best.pt` + merged `best.pt` |
| **[`synthetic_textbooks/`](synthetic_textbooks/README.md)** | `[Planned]` | **Synthetic Data Distillation** — generate crisp textbook/QA `.txt` lessons from a stronger teacher model or curated docs to pack high-signal knowledge into `322M` | `learn_by_docs/synthetic_textbooks/checkpoints/best.pt` |

## Quick Commands
```bash
bash learn_by_docs/tiny_shakespeare/train.sh
bash learn_by_docs/tiny_shakespeare/sample.sh
```
