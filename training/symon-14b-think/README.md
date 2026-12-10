# Symon-14B-Think (`symon-14b-think`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Explicit <think> CoT reasoning dense LM
- **Closest Reference Tier:** [deepseek-ai/DeepSeek-R1-Distill-Qwen-14B](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-14B)
- **Training Sources:** 14B base + verified <think> math/code CoT trajectories + R1 distillation
- **Context Stage:** 32k-128k
- **Post-Train RL:** GRPO on math/code verifiers
- **RTX 5070 Ti Serve Fit:** ~9-11 GB VRAM (Q4_K_M)
- **RTX 5070 Ti Trainability:** LoRA / QLoRA + local GRPO
- **Est. Disk Size:** ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M
- **Est. Training Time:** ~days on 8-64x H100 from 14B base (~1+ month cluster from scratch)
