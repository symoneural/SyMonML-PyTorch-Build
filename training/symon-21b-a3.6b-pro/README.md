# Symon-21B-A3.6B-Pro (`symon-21b-a3.6b-pro`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Sparse MoE + RLVR (32 experts, top-4 active, ~3.6B active)
- **Closest Reference Tier:** [openai/gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b)
- **Training Sources:** Filtered STEM/web docs + multi-channel analysis/final traces + tool/sandbox traces
- **Context Stage:** 128k Context Parallel
- **Post-Train RL:** Heavy GRPO/RLVR + configurable reasoning effort
- **RTX 5070 Ti Serve Fit:** ~15-16 GB VRAM (MXFP4)
- **RTX 5070 Ti Trainability:** QLoRA + local GRPO (Unsloth-style) only
- **Est. Disk Size:** ~42 GB BF16 / ~11.3-13.8 GB MXFP4/Q4
- **Est. Training Time:** ~weeks on 512-2048x H100/H200 (~1-3 days QLoRA+GRPO adapt on 5070 Ti)
