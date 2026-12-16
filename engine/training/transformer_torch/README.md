# `engine/training/transformer_torch/`

**Status:** `ACTIVE` (primary single-GPU engine)

PyTorch dense & sparse-MoE CausalLM engine powering Symon's working tracks without duplicating standalone folders or breaking MinIO S3 artifact keys (`local/symon-model-training/...`):

- `../../../training/symon-322m-instruct/pretrain/` — high-speed `uint16` `.bin` pretraining (`fineweb_322m`, `long_context_322m`, `moe_sparse_600m`)
- `../../../training/symon-14b-coder/` — code LoRA and FIM
- `../../../training/symon-322m-instruct/sft/` & `../../../training/symon-322m-instruct/align/` — assistant-masked Chat SFT and DPO (`live_teach.py` in `engine/learning/`)
- `../../../training/symon-322m-instruct/deploy/` — Symon SafeTensors (`SymonForCausalLM`) + GGUF export & local serving

**Models using this engine family:**
- `symon-322m-instruct` *(active local)*
- `symon-14b-coder` *(planned FIM + Code LoRA)*
