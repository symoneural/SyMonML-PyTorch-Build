# Symon-Restyle (`symon-restyle`)

- **Lineup / Group:** `imager` (`IMAGE -> IMAGE` · Wave `C / LATER · ASAP #4` · Priority #4)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/latent_diffusion/`
- **Shared Symon Core:** `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors`
- **Job:** Redraw, not restore (source photo -> chosen style preset; no text needed in v1)
- **Architecture Target:** 150-350M total: image-conditioned latent diffusion; fixed style presets
- **Closest Reference Tier:** [ControlNet (Image structure control)](https://huggingface.co/lllyasviel/sd-controlnet-canny) *(reference weights not bundled)*
- **Training Sources:** Paired source/reference renders from owned assets and documented transformations
- **Held-Out Test:** Same silhouette and pose; blind style check on unseen subjects
- **Weights on Disk (FP16/BF16):** 300-700 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 6-10 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Paired renders from owned assets & documented transforms only

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon-restyle/01_preflight.sh
bash scripts/symon-restyle/02_prepare_data.sh
bash scripts/symon-restyle/03_train.sh smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon-restyle/04_export_and_verify.sh
bash scripts/symon-restyle/05_commission.sh
```
