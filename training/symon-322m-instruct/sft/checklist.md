# Checklist — Track 11 · Full-Weight ChatML Instruction SFT

Recommended Final Checkpoint: `training/symon-322m-instruct/sft/checkpoints/best.pt`

- [ ] Format `50k–100k` clean dialogues (SmolTalk/UltraChat + your `sessions/interactions.jsonl`) into `data/`
- [ ] Verify `ignore_index=-100` unit test (zero gradient on prompt tokens) using spare vocab IDs `50257/50258`
- [ ] Train `2–3` epochs (`lr: 2e-5 -> 2e-6`, `dropout=0.05`) monitoring held-out assistant `val_loss`
- [ ] Verify clean `<|im_end|>` stopping & 20-prompt chat rubric
