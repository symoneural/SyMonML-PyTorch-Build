# Checklist — Track 8 · Code & Fill-in-the-Middle LoRA

Recommended Final Checkpoint: `learn_by_code/code_lora_322m/checkpoints/adapter_best.pt` + merged `best.pt`

- [ ] Collect clean Python/code files into `learn_by_code/code_lora_322m/data/` (respecting licences)
- [ ] Format prefix/suffix/middle FIM spans + standard autoregressive code windows
- [ ] Train LoRA adapters (`r=16`, `~5 GB` VRAM) tracking syntax-valid completion rate
- [ ] Run automated `ast.parse()` validity test on 100 generated Python completions & export merged `best.pt`
