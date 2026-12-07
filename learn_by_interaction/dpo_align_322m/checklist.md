# Checklist — Track 12 · Direct Preference Optimization (DPO)

Recommended Final Checkpoint: `learn_by_interaction/dpo_align_322m/checkpoints/best.pt` (`margin > +0.5`, `acc > 65%`)

- [ ] Merge your `learn_by_interaction/sessions/interactions.jsonl` corrections + `20k–50k` UltraFeedback pairs into `data/`
- [ ] Verify policy (`--grad-ckpt`) + frozen BF16 reference (`615 MB`) fits `< 14.0 GB` VRAM
- [ ] Train `1` epoch (`beta=0.1`, `lr=5e-6`) tracking `rewards/margin` & `rewards/accuracy`
- [ ] Confirm held-out preference accuracy `> 65%` and run blind A/B test vs SFT
