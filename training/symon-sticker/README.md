# Symon-Sticker (`symon-sticker`)

- **Lineup / Group:** `imager` (`IMAGE -> PNG` · Wave `A / FIRST · ASAP #1` · Priority #1)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/vision_cnn/`
- **Shared Symon Core:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`
- **Job:** Cut out the subject (photo -> transparent RGBA PNG + optional outline)
- **Architecture Target:** 20-120M segmentation and alpha matting; deterministic outline post-process
- **Closest Reference Tier:** [BiRefNet-lite (Foreground cutout)](https://huggingface.co/ZhengPeng7/BiRefNet_lite) *(reference weights not bundled)*
- **Training Sources:** Owned photos with masks and soft edges; hold out hair, cables, and clutter
- **Held-Out Test:** Boundary accuracy and clean alpha; preserve original subject and colors
- **Weights on Disk (FP16/BF16):** 40-240 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 2-4 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Owned photos & alpha masks only; hair/cables/clutter held out from training

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon-sticker/01_preflight.sh
bash scripts/symon-sticker/02_prepare_data.sh
bash scripts/symon-sticker/03_train.sh smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon-sticker/04_export_and_verify.sh
bash scripts/symon-sticker/05_commission.sh
```
