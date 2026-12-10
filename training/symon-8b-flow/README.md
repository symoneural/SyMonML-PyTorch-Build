# Symon-8B-Flow (`symon-8b-flow`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/hybrid_mamba/`
- **Core Type:** Mamba-2 SSM + attention hybrid
- **Closest Reference Tier:** [nvidia/Nemotron-H-8B-Base-8K](https://huggingface.co/nvidia/Nemotron-H-8B-Base-8K)
- **Training Sources:** Web/book/code long-document streams (128k+) + tool/instruction sets
- **Context Stage:** 128k+ (near-flat KV memory)
- **Post-Train RL:** ProRL / preference tuning
- **RTX 5070 Ti Serve Fit:** ~5-8 GB VRAM (Q4/FP8)
- **RTX 5070 Ti Trainability:** LoRA / small Mamba prototypes
- **Est. Disk Size:** ~16 GB BF16 / ~4.8-5.5 GB Q4_K_M
- **Est. Training Time:** ~1-3 weeks on 256-512x H100 from scratch (hrs-1 day QLoRA on 5070 Ti)
