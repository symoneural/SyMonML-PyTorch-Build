# Symon-Upscale (`symon-upscale`)

- **Lineup / Group:** `imager` (`IMAGE -> 2x IMAGE` · Wave `B / NEXT · ASAP #2` · Priority #2)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/vision_cnn/`
- **Shared Symon Core:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`
- **Job:** Increase resolution (low-resolution image -> 2x image)
- **Architecture Target:** 20-80M residual super-resolution CNN; deterministic first pass
- **Closest Reference Tier:** [Real-ESRGAN x2plus (2x super-resolution)](https://huggingface.co/ai-forever/Real-ESRGAN) *(reference weights not bundled)*
- **Training Sources:** High-resolution originals paired with downsampled, compressed, and optically blurred inputs
- **Held-Out Test:** Compare with bicubic; reject changed serial numbers and fabricated texture
- **Weights on Disk (FP16/BF16):** 40-160 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 2-5 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** High-res owned originals paired with deterministic blur/downsample; reject fabricated serial texture

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon-upscale/01_preflight.sh
bash scripts/symon-upscale/02_prepare_data.sh
bash scripts/symon-upscale/03_train.sh smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon-upscale/04_export_and_verify.sh
bash scripts/symon-upscale/05_commission.sh
```
