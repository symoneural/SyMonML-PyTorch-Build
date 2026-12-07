# Checklist — Track 7 · Sparse 8× Top-2 Mixture-of-Experts (~600M)

Recommended Final Checkpoint: `learn_by_bin/moe_sparse_600m/checkpoints/best.pt` (`val_loss ≤ 2.95`, balanced routing)

- [ ] Implement `MoERouter` + `MoEBlock` (Top-2 + aux balance loss `alpha=0.01`) & pass router unit tests
- [ ] Pass 3-step VRAM preflight under `14.5 GB` (`--grad-ckpt`, `mb=4` or 8-bit AdamW)
- [ ] Reuse `learn_by_bin/fineweb_322m/data/` (`2.50B` tokens, zero extra disk)
- [ ] Verify all 8 experts stay `8%–18%` load and compare `val_loss` vs dense `fineweb_322m`
