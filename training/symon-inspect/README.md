# Symon-Inspect (`symon-inspect`)

- **Lineup / Group:** `vision` (`IMAGE -> MAP` · Wave `B / NEXT` · Priority #7)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/vision_cnn/`
- **Shared Symon Core:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`
- **Job:** Flag unusual regions (machine image -> defect heatmap or unverified result)
- **Architecture Target:** 10-80M CNN anomaly/detection encoder; begin with one part type
- **Closest Reference Tier:** Symon First-Party Patch Anomaly CNN (MVTec Excluded)
- **Training Sources:** Good parts plus documented defect examples; split by part and production batch (NO MVTec)
- **Held-Out Test:** Report missed defects and false rejects at a fixed threshold; no auto-pass
- **Weights on Disk (FP16/BF16):** 20-160 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 2-4 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** STRICT BLOCK on MVTec benchmark data for commercial training or validation (REV 03 footnote 1)

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon_model_ops.sh symon-inspect preflight
bash scripts/symon_model_ops.sh symon-inspect prepare
bash scripts/symon_model_ops.sh symon-inspect train smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon_model_ops.sh symon-inspect export
bash scripts/symon_model_ops.sh symon-inspect commission
```
