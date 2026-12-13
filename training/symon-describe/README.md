# Symon-Describe (`symon-describe`)

- **Lineup / Group:** `vision` (`IMAGE -> TEXT` · Wave `C / LATER` · Priority #10)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/multimodal_omni/`
- **Shared Symon Core:** `training/symon-322m-instruct/pretrain/checkpoints/best.pt (text trunk compatibility)`
- **Job:** Explain what is visible (image -> grounded caption or Q&A + abstain)
- **Architecture Target:** 120-360M total: vision encoder + compact text decoder; narrow first-party scope
- **Closest Reference Tier:** Symon First-Party Grounded Vision-Language Decoder
- **Training Sources:** Owned images with captions, grounded Q&A and unanswerable cases
- **Held-Out Test:** Score grounded facts; reject invented labels, objects and readings
- **Weights on Disk (FP16/BF16):** 240-720 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 3-8 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Owned captioned images + explicit unanswerable abstention examples only

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon_model_ops.sh symon-describe preflight
bash scripts/symon_model_ops.sh symon-describe prepare
bash scripts/symon_model_ops.sh symon-describe train smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon_model_ops.sh symon-describe export
bash scripts/symon_model_ops.sh symon-describe commission
```
