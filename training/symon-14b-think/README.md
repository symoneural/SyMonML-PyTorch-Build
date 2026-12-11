# Symon-14B-Think (`symon-14b-think`)

- **Status:** `engine_ready`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Explicit <think> CoT reasoning dense LM
- **Closest Reference Tier:** Symon First-Party CoT Reasoning Transformer (14B GRPO)
- **Training Sources:** 14B base + verified <think> math/code CoT trajectories + synthetic trace distillation
- **Context Stage:** 32k-128k
- **Post-Train RL:** GRPO on math/code verifiers
- **RTX 5070 Ti Serve Fit:** ~9-11 GB VRAM (Q4_K_M)
- **RTX 5070 Ti Trainability:** LoRA / GRPO on Symon-14B trunk only (scratch requires cluster)
- **Est. Disk Size:** ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M
- **Est. Training Time:** ~1+ month cluster scratch (~days GRPO after Symon 14B trunk)
