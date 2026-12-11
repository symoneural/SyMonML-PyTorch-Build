# Symon-8B-Flow (`symon-8b-flow`)

- **Status:** `engine_ready`
- **Engine Family:** `training/engines/hybrid_mamba/`
- **Core Type:** Mamba-2 SSM + attention hybrid
- **Closest Reference Tier:** Symon First-Party Mamba-2 SSM + Attention Hybrid (8B)
- **Training Sources:** Web/book/code long-document streams (128k+) + tool/instruction sets
- **Context Stage:** 128k+ (near-flat KV memory)
- **Post-Train RL:** ProRL / preference tuning
- **RTX 5070 Ti Serve Fit:** ~5-8 GB VRAM (Q4/FP8)
- **RTX 5070 Ti Trainability:** LoRA / small Mamba prototypes
- **Est. Disk Size:** ~16 GB BF16 / ~4.8-5.5 GB Q4_K_M
- **Est. Training Time:** ~1-3 weeks cluster scratch on 256-512x H100 (zero external base weights)
