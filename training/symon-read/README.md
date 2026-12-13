# Symon-Read (`symon-read`)

- **Lineup / Group:** `vision` (`IMAGE -> TEXT` · Wave `A / FIRST` · Priority #6)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/vision_cnn/`
- **Shared Symon Core:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`
- **Job:** Read exact characters (nameplate/doc crop -> literal text, confidence & bbox)
- **Architecture Target:** 10-60M OCR detector + recognizer; not an LLM
- **Closest Reference Tier:** Symon First-Party Compact OCR Sequence CNN+BiGRU
- **Training Sources:** Synthetic and owned labels with glare, rotation and wear; hold out label designs
- **Held-Out Test:** Exact-string accuracy; flag uncertain digits instead of completing them
- **Weights on Disk (FP16/BF16):** 20-120 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 1-3 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Synthetic & owned nameplate labels only; never autocomplete unreadable digits

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon_model_ops.sh symon-read preflight
bash scripts/symon_model_ops.sh symon-read prepare
bash scripts/symon_model_ops.sh symon-read train smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon_model_ops.sh symon-read export
bash scripts/symon_model_ops.sh symon-read commission
```
