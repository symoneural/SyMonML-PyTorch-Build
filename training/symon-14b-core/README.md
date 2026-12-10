# Symon-14B-Core (`symon-14b-core`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Dense generalist flagship
- **Closest Reference Tier:** [Qwen/Qwen3-14B](https://huggingface.co/Qwen/Qwen3-14B)
- **Training Sources:** Web crawl + STEM textbooks + multilingual + synthetic SFT/DPO
- **Context Stage:** 32k-128k YaRN
- **Post-Train RL:** DPO + rubric RL
- **RTX 5070 Ti Serve Fit:** ~9-11 GB VRAM (Q4_K_M)
- **RTX 5070 Ti Trainability:** LoRA / QLoRA only
- **Est. Disk Size:** ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M
- **Est. Training Time:** ~1-2+ months on 512-2048x H100 from scratch (hrs-2 days QLoRA on 5070 Ti)
