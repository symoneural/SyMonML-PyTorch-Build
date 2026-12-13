# Symon-322M-Instruct (`symon-322m-instruct`)

- **Status:** `active_local`
- **Engine Family:** `training/engines/transformer_torch/`
- **Core Type:** Compact dense causal LM (RoPE + GQA + SwiGLU + QK-Norm)
- **Closest Reference Tier:** Symon First-Party 322M Compact Causal LM (RoPE + GQA + QK-Norm)
- **Training Sources:** FineWeb-Edu (4.70B tok, 36k base) + oasst2 & aya Apache-2.0 split (24,384 train / 1,277 val)
- **Context Stage:** 1k (4k planned in `training/symon-322m-instruct/` extended-context stage)
- **Post-Train RL:** Planned (`training/symon-322m-instruct/align/dpo/`)
- **RTX 5070 Ti Serve Fit:** 258 MiB VRAM / CPU (llama-server Q8_0/Q4_K_M)
- **RTX 5070 Ti Trainability:** Full pretrain + Chat SFT from scratch on 1x RTX 5070 Ti
- **Est. Disk Size:** 713 MB BF16 best.pt / ~200-329 MB GGUF (3.7 GB w/ optimizer latest.pt)
- **Est. Training Time:** ~2 days on 1x 5070 Ti (~36-45h base pretrain + ~2h SFT)

## Local Artifacts & Entry Points
- **base_checkpoint**: `training/symon-322m-instruct/pretrain/checkpoints/best.pt`
- **sft_manifest**: `training/symon-322m-instruct/sft/data/commercial-7h/frozen/MANIFEST.json`
- **latest_sft_run**: `training/symon-322m-instruct/sft/runs/commercial-7h/continue-3040-20261209-232515`
- **exporter**: `training/engines/transformer_torch/export_hf_and_gguf.py`
