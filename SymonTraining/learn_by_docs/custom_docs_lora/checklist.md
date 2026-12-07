# Checklist — Track 2 · Custom Docs LoRA (.txt/.md Adaptation)

Recommended Final Checkpoint: `learn_by_docs/custom_docs_lora/checkpoints/adapter_best.pt` + merged `best.pt`

- [ ] Drop your `.txt`/`.md` documents into `learn_by_docs/custom_docs_lora/data/`
- [ ] Implement `LoRALinear` (`r=16`, `alpha=32`) with init-identity (`diff=0.0`) & merge-equivalence (`<1e-5`) tests
- [ ] Train `< 2%` params (`~5 GB` VRAM, dual-monitor safe) tracking domain & general `val_loss`
- [ ] Export `< 15 MB` `adapter_best.pt` and zero-overhead merged `best.pt`
