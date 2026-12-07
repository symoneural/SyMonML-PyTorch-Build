# Checklist — Track 3 · Synthetic Textbook Distillation

Recommended Final Checkpoint: `learn_by_docs/synthetic_textbooks/checkpoints/best.pt`

- [ ] Generate or curate `50M–200M` tokens of clean textbook/QA prose into `data/`
- [ ] Deduplicate and verify formatting quality on 50 random samples
- [ ] Mid-train `322M` from `fineweb_322m/best.pt` with cosine cooldown (`lr: 1e-4 -> 1e-5`)
- [ ] Verify sharper explanation quality & lower `val_loss` on held-out QA evals
