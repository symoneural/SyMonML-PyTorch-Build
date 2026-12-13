# Symon-Repair (`symon-repair`)

- **Lineup / Group:** `imager` (`MASKED -> IMAGE` · Wave `C / LATER` · Priority #9)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/latent_diffusion/`
- **Shared Symon Core:** `training/engines/latent_diffusion/core/symon_{vae,unet}_core.safetensors`
- **Job:** Fill a selected region (photo + edit mask -> plausible fill inside mask)
- **Architecture Target:** 100-300M total: mask-conditioned latent diffusion; copy unmasked pixels back
- **Closest Reference Tier:** Symon First-Party Mask-Guided Latent Inpainting Diffusion
- **Training Sources:** Owned clean images with synthetic scratches, holes and occlusions
- **Held-Out Test:** Outside mask must be bit-identical; inside-mask quality on unseen holes
- **Weights on Disk (FP16/BF16):** 200-600 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 5-10 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Owned clean images with synthetic holes/scratches; outside-mask bytes strictly preserved

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon_model_ops.sh symon-repair preflight
bash scripts/symon_model_ops.sh symon-repair prepare
bash scripts/symon_model_ops.sh symon-repair train smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon_model_ops.sh symon-repair export
bash scripts/symon_model_ops.sh symon-repair commission
```
