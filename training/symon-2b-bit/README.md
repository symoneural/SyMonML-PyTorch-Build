# Symon-2B-Bit (`symon-2b-bit`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/bitnet_158/`
- **Core Type:** Native 1.58-bit ternary {-1, 0, +1} causal LM
- **Closest Reference Tier:** [microsoft/bitnet-b1.58-2B-4T](https://huggingface.co/microsoft/bitnet-b1.58-2B-4T)
- **Training Sources:** DCLM / FineWeb-Edu + math/synthetic text + SFT/DPO pairs
- **Context Stage:** 4k
- **Post-Train RL:** DPO preference tuning
- **RTX 5070 Ti Serve Fit:** < 1 GB VRAM (1.58-bit packed)
- **RTX 5070 Ti Trainability:** Small 1.58-bit experiments or LoRA
- **Est. Disk Size:** ~4.0 GB BF16 / ~400-600 MB 1.58-bit
- **Est. Training Time:** ~1-2 weeks on 64-128x H100 from scratch (~1-2 days LoRA/DPO on 5070 Ti)
