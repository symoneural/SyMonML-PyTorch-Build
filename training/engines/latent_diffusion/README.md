# `training/engines/latent_diffusion`

First-party PyTorch + CUDA latent diffusion engine for **Wave C (`C / LATER`) Symon Imager** models (`REV 03`):

| Task | Model ID | I/O | Conditioning & Invariants | Wave |
| :--- | :--- | :--- | :--- | :---: |
| `generate` | `symon-generate` | `TEXT -> IMAGE` | Token prompt encoder + latent UNet denoiser; checks diversity & memorization | C / LATER |
| `restyle` | `symon-restyle` | `IMAGE -> IMAGE` | Sobel structure map + fixed style presets (no text required in v1) | C / LATER |
| `repair` | `symon-repair` | `MASKED -> IMAGE` | Mask-conditioned latent UNet + bit-identical outside-mask pixel copy | C / LATER |

## Usage inside SymonStack `.venv`

```bash
.venv/bin/python -u training/engines/latent_diffusion/diffusion_model.py \
  --task repair --mode smoke --model-dir training/symon-repair --steps 10 --device cpu
```
