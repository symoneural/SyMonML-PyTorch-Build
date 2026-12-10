# Symon-7B-Omni (`symon-7b-omni`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/multimodal_omni/`
- **Core Type:** End-to-end Voice + Vision + Text Thinker-Talker Omni
- **Closest Reference Tier:** [Qwen/Qwen2.5-Omni-7B](https://huggingface.co/Qwen/Qwen2.5-Omni-7B)
- **Training Sources:** Text + ASR/speech audio + video/image pairs + speech transcripts
- **Context Stage:** Multimodal temporal sync (TMRoPE)
- **Post-Train RL:** Audio prosody + helpfulness RL
- **RTX 5070 Ti Serve Fit:** ~7-10 GB VRAM (Q4/AWQ)
- **RTX 5070 Ti Trainability:** Adapter SFT (modalities/)
- **Est. Disk Size:** ~15-22 GB BF16 / ~5.5-7.5 GB Q4/AWQ
- **Est. Training Time:** ~2-4 weeks on 256-512x H100 from scratch (~1-3 days adapter SFT on 5070 Ti)
