# Symon-14B-Coder (`symon-14b-coder`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Code completion (FIM) & repo debugging agent
- **Closest Reference Tier:** [Qwen/Qwen2.5-Coder-14B-Instruct](https://huggingface.co/Qwen/Qwen2.5-Coder-14B-Instruct)
- **Training Sources:** OSS repos (FIM spans) + git commits + stack traces + docs + unit tests
- **Context Stage:** 32k-128k
- **Post-Train RL:** Unit-test pass/fail RL
- **RTX 5070 Ti Serve Fit:** ~9-11 GB VRAM (Q4_K_M)
- **RTX 5070 Ti Trainability:** LoRA / QLoRA on repository tasks
- **Est. Disk Size:** ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M
- **Est. Training Time:** ~2-4 weeks on 512-1024x H100 from scratch (hrs-2 days QLoRA on 5070 Ti)
