# Symon-14B-Core (`symon-14b-core`)

- **Status:** `engine_ready`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Dense generalist flagship
- **Closest Reference Tier:** Symon First-Party Dense Flagship Transformer (14B YaRN)
- **Training Sources:** Web crawl + STEM textbooks + multilingual + synthetic SFT/DPO
- **Context Stage:** 32k-128k YaRN
- **Post-Train RL:** DPO + rubric RL
- **RTX 5070 Ti Serve Fit:** ~9-11 GB VRAM (Q4_K_M)
- **RTX 5070 Ti Trainability:** LoRA / SFT on Symon-trained trunk only (scratch requires cluster)
- **Est. Disk Size:** ~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M
- **Est. Training Time:** ~1-2+ months cluster scratch on 512-2048x H100 (zero external base weights)
