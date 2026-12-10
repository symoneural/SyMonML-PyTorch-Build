# Symon-Restore (`symon-restore`)

- **Lineup / Group:** `imager` (`IMAGE -> IMAGE` · Wave `A / FIRST` · Priority #5)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/vision_cnn/`
- **Shared Symon Core:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`
- **Job:** Recover real detail (noisy or blurred photo -> cleaner photo)
- **Architecture Target:** 20-40M residual CNN or image U-Net; one pass, no diffusion
- **Closest Reference Tier:** [NAFNet (Direct restoration)](https://huggingface.co/opencv/deblurring_nafnet) *(reference weights not bundled)*
- **Training Sources:** Owned clean photos with synthetic and real camera noise; split by physical object
- **Held-Out Test:** Noise reduction without erasing defects; preserve edges and printed digits
- **Weights on Disk (FP16/BF16):** 40-80 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 2-4 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Owned clean photos split strictly by physical object_id; zero unverified external weights bundled

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon-restore/01_preflight.sh
bash scripts/symon-restore/02_prepare_data.sh
bash scripts/symon-restore/03_train.sh smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon-restore/04_export_and_verify.sh
bash scripts/symon-restore/05_commission.sh
```
