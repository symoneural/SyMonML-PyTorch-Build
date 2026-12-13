# Checklist — Track 8 · Code & Fill-in-the-Middle LoRA

Recommended Final Checkpoint: `training/symon-14b-coder/code_lora/checkpoints/adapter_best.pt` + merged `best.pt`

- [ ] Collect clean Python/code files into `training/symon-14b-coder/code_lora/data/` (respecting licences)
- [ ] Format prefix/suffix/middle FIM spans + standard autoregressive code windows
- [ ] Train LoRA adapters (`r=16`, `~5 GB` VRAM) tracking syntax-valid completion rate
- [ ] Run automated `ast.parse()` validity test on 100 generated Python completions & export merged `best.pt`
