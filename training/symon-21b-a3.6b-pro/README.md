# Symon-21B-A3.6B-Pro (`symon-21b-a3.6b-pro`)

- **Status:** `engine_ready`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Sparse MoE + RLVR (32 experts, top-4 active, ~3.6B active)
- **Closest Reference Tier:** Symon First-Party Sparse MoE Transformer (32 Experts, Top-4)
- **Training Sources:** Filtered STEM/web docs + multi-channel analysis/final traces + tool/sandbox traces
- **Context Stage:** 128k Context Parallel
- **Post-Train RL:** Heavy GRPO/RLVR + configurable reasoning effort
- **RTX 5070 Ti Serve Fit:** ~15-16 GB VRAM (MXFP4)
- **RTX 5070 Ti Trainability:** Cluster MoE scratch trunk (local MoE prototypes at <=1B on 5070 Ti)
- **Est. Disk Size:** ~42 GB BF16 / ~11.3-13.8 GB MXFP4/Q4
- **Est. Training Time:** ~weeks cluster scratch on 512-2048x H100/H200 (zero external base weights)
