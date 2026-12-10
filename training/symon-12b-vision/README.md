# Symon-12B-Vision (`symon-12b-vision`)

- **Status:** `planned_recipe`
- **Engine Family:** `training/engines/multimodal_omni/`
- **Core Type:** Dense Vision-Language multimodal (text + image)
- **Closest Reference Tier:** [google/gemma-3-12b-it](https://huggingface.co/google/gemma-3-12b-it)
- **Training Sources:** Web text + paired image-text, OCR docs, charts, UI screenshots
- **Context Stage:** 128k interleaved sliding-window attention
- **Post-Train RL:** Multimodal RLHF
- **RTX 5070 Ti Serve Fit:** ~8-10 GB VRAM (Q4_K_M + vision)
- **RTX 5070 Ti Trainability:** Vision-LoRA / VLM SFT
- **Est. Disk Size:** ~24.4 GB BF16 / ~6.8-7.5 GB Q4_K_M + mmproj
- **Est. Training Time:** ~2-4 weeks on 512-1024x H100 from scratch (hrs-2 days Vision-LoRA on 5070 Ti)
