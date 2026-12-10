# Symon-Describe (`symon-describe`)

- **Lineup / Group:** `vision` (`IMAGE -> TEXT` · Wave `C / LATER` · Priority #10)
- **Status:** `engine_ready`
- **Engine Family:** `training/engines/multimodal_omni/`
- **Shared Symon Core:** `training/symon-322m-instruct/pretrain/checkpoints/best.pt (text trunk compatibility)`
- **Job:** Explain what is visible (image -> grounded caption or Q&A + abstain)
- **Architecture Target:** 120-360M total: vision encoder + compact text decoder; narrow first-party scope
- **Closest Reference Tier:** [SmolVLM-256M (Compact vision-language)](https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct) *(reference weights not bundled)*
- **Training Sources:** Owned images with captions, grounded Q&A and unanswerable cases
- **Held-Out Test:** Score grounded facts; reject invented labels, objects and readings
- **Weights on Disk (FP16/BF16):** 240-720 MB FP16 / BF16 only
- **Serving VRAM Budget (Probe, Not Measured):** 3-8 GiB VRAM (probe budget, not measured)
- **Commercial / Provenance Guard:** Owned captioned images + explicit unanswerable abstention examples only

## Quick Commands (`.venv` Integrated)

```bash
bash scripts/symon-describe/01_preflight.sh
bash scripts/symon-describe/02_prepare_data.sh
bash scripts/symon-describe/03_train.sh smoke       # or 'run' for full CUDA BF16 training
bash scripts/symon-describe/04_export_and_verify.sh
bash scripts/symon-describe/05_commission.sh
```
