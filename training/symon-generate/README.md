# Symon-Generate (`symon-generate`)

- **Lineup / Group:** `imager` (`TEXT -> IMAGE` · Wave `C / LATER · ASAP #3` · Priority #3)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/latent_diffusion/`
- **Shared Symon Core:** `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors`
- **Job:** Create a new image (short text prompt -> original picture)
- **Architecture Target:** 200-500M total: text encoder, latent denoiser and image autoencoder
- **Closest Reference Tier:** [Stable Diffusion v1 (Text-conditioned diffusion)](https://huggingface.co/CompVis/stable-diffusion-v1-4) *(reference weights not bundled)*
- **Training Sources:** Licensed or first-party captioned images; begin with a narrow class of scenes
- **Held-Out Test:** Prompt adherence on new combinations; diversity and memorization checks
- **Weights on Disk (FP16/BF16):** 400-1,000 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 6-12 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Licensed or first-party captioned scenes only; diversity & memorization verified

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon-generate/01_preflight.sh
bash scripts/symon-generate/02_prepare_data.sh
bash scripts/symon-generate/03_train.sh smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon-generate/04_export_and_verify.sh
bash scripts/symon-generate/05_commission.sh
```
