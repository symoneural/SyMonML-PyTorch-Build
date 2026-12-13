# Symon-Compare (`symon-compare`)

- **Lineup / Group:** `vision` (`2 IMAGES -> MAP` · Wave `B / NEXT` · Priority #8)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/vision_cnn/`
- **Shared Symon Core:** `training/engines/vision_cnn/core/symon_vision_core.safetensors`
- **Job:** Find what changed (reference + new view -> aligned change map & alignment status)
- **Architecture Target:** 20-100M paired encoder and change head; align images before comparing
- **Closest Reference Tier:** Symon First-Party Siamese Change-Detection CNN
- **Training Sources:** Owned before/after views with labeled changes and no-change nuisances
- **Held-Out Test:** Ignore lighting or pose drift; localize real changes and mark failed alignment
- **Weights on Disk (FP16/BF16):** 40-200 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 2-5 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Owned before/after inspection views only

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon_model_ops.sh symon-compare preflight
bash scripts/symon_model_ops.sh symon-compare prepare
bash scripts/symon_model_ops.sh symon-compare train smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon_model_ops.sh symon-compare export
bash scripts/symon_model_ops.sh symon-compare commission
```
