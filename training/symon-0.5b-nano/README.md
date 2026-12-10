# Symon-0.5B-Nano (`symon-0.5b-nano`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Dense causal LM (edge chat tier)
- **Closest Reference Tier:** [HuggingFaceTB/SmolLM2-360M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct)
- **Training Sources:** FineWeb-Edu + DCLM + The Stack + SmolTalk + synthetic SFT/DPO
- **Context Stage:** 8k-32k RoPE
- **Post-Train RL:** DPO / online preference
- **RTX 5070 Ti Serve Fit:** < 1 GB VRAM (BF16 or Q8)
- **RTX 5070 Ti Trainability:** Full from scratch (~360M-500M) with larger corpus
- **Est. Disk Size:** ~0.7-1.2 GB BF16 / ~250-450 MB Q4_K_M
- **Est. Training Time:** ~days on 64x H100 from scratch (<1 day SFT/DPO on 5070 Ti)
