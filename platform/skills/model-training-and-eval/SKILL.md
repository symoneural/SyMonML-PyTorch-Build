---
name: model-training-and-eval
description: >-
  Execute reproducible dataset curation, overlap validation, QLoRA SFT/GRPO, GGUF export, and held-out evaluations.
license: SymonSaysLLC Proprietary License 1.0
---

# model-training-and-eval

## Permissions Required
- **Classification:** Class A/B (training/ scripts & GPU budget guard)

## Verified SymonStack References
- `training/registry.json`
- `training/symon-27b/finetune_symon27b.py`
- `scripts/verify_fresh_holdout_no_overlap.py`
- `docs/MODEL-ENGINEERING-ROADMAP.md`

## Procedure
1. Check `nvidia-smi` free VRAM and run `bash scripts/symoncloud_storage.sh guard --needed-gb 15` before launching training.
2. Verify base model & dataset license eligibility and run train/validation decontamination (`verify_fresh_holdout_no_overlap.py`).
3. Quantize & calibrate with `llama-imatrix` / `llama-quantize`, benchmark against `Symon 27B` baseline, and push verified weights via `make sync-push` / `symoncloud_storage.sh`.

## Verification Step
```bash
/home/google/SymonStack/.venv/bin/python /home/google/SymonStack/training/test_all.py
```
