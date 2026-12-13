# Checklist — Track 7 · Sparse 8× Top-2 Mixture-of-Experts (~600M)

Recommended Final Checkpoint: `training/symon-21b-a3.6b-pro/moe/checkpoints/best.pt` (`val_loss ≤ 2.95`, balanced routing)

- [ ] Implement `MoERouter` + `MoEBlock` (Top-2 + aux balance loss `alpha=0.01`) & pass router unit tests
- [ ] Pass 3-step VRAM preflight under `14.5 GB` (`--grad-ckpt`, `mb=4` or 8-bit AdamW)
- [ ] Reuse `training/symon-322m-instruct/pretrain/data/` (`2.50B` tokens, zero extra disk)
- [ ] Verify all 8 experts stay `8%–18%` load and compare `val_loss` vs dense `fineweb_322m`
