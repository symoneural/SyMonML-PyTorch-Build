# `training/engines/vision_cnn`

First-party PyTorch + CUDA deterministic visual engine for the single-pass **Symon Imager** and **Symon Vision** lineup (`REV 03`):

| Task | Model ID | I/O | Architecture | Wave |
| :--- | :--- | :--- | :--- | :---: |
| `restore` | `symon-restore` | `IMAGE -> IMAGE` | Residual NAF-style U-Net (`No Diffusion`) | A / FIRST |
| `sticker` | `symon-sticker` | `IMAGE -> PNG` | Segmentation + Soft Alpha Matte + Deterministic Outline | A / FIRST |
| `read` | `symon-read` | `IMAGE -> TEXT` | Depthwise CNN + BiGRU CTC OCR + Confidence Gate | A / FIRST |
| `upscale` | `symon-upscale` | `IMAGE -> 2x IMAGE` | Residual CNN + PixelShuffle `2x` SR | B / NEXT |
| `inspect` | `symon-inspect` | `IMAGE -> MAP` | Patch Feature Distance Anomaly Scorer (No MVTec) | B / NEXT |
| `compare` | `symon-compare` | `2 IMAGES -> MAP` | Siamese Alignment + Change Segmentation Head | B / NEXT |

## Usage inside SymonStack `.venv`

```bash
.venv/bin/python -u training/engines/vision_cnn/vision_cnn_model.py \
  --task restore --mode smoke --model-dir training/symon-restore --steps 12 --device cpu
```
