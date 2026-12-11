# `training/engines/transformer_torch/`

**Status:** `ACTIVE` (primary single-GPU engine)

PyTorch dense & sparse-MoE CausalLM engine powering Symon's working tracks without duplicating standalone folders or breaking MinIO S3 artifact keys (`local/symon-model-training/...`):

- `../../learn_by_docs/` — raw `.txt` / `.md` baseline & LoRA
- `../../learn_by_bin/` — high-speed `uint16` `.bin` pretraining (`fineweb_322m`, `tinystories_322m`, `long_context_322m`, `moe_sparse_600m`)
- `../../learn_by_code/` — code LoRA (`code_lora_322m`) & deterministic GRPO (`reasoning_grpo_322m`)
- `../../learn_by_interaction/` — assistant-masked Chat SFT (`sft_chat_322m`), DPO (`dpo_align_322m`), live teaching
- `../../deploy/` — Symon SafeTensors (`SymonForCausalLM`) + GGUF export & local serving

**Models using this engine family:**
- `symon-322m-instruct` *(active local)*
- `symon-0.5b-nano` *(planned)*
- `symon-14b-core` *(planned cluster scratch base)*
- `symon-14b-think` *(planned CoT + GRPO)*
- `symon-14b-coder` *(planned FIM + Code LoRA)*
- `symon-21b-a3.6b-pro` *(planned sparse MoE + GRPO / MXFP4)*
