# Reproducible 36k → chat SFT baseline

This is one isolated, 100-step replayable baseline, not a deployment or a claim of bit-for-bit GPU parity. It initializes from the exact FineWeb 36k checkpoint. It never ingests private lessons, uses Alpaca, resumes old SFT state, changes serving, or writes checkpoints into the checkout.

Use a committed checkout of the review branch on SYMON. Run the following **from the repo root**, using the already-qualified project Python environment. Keep the checkout fixed for both repeats. The first step reads only the pinned public [UltraChat train_sft split](https://huggingface.co/datasets/HuggingFaceH4/ultrachat_200k/tree/8049631). It freezes 2,000 unique tokenized rows. Exact tokenized initial prompt groups never cross the train/validation split. This is not a semantic deduplication or a locked final holdout.

```bash
set -e
cd /home/google/SymonStack
PY=".venv/bin/python"
RUNNER="SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py"
BASE="SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt"
DATA_DIR="SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k"

# Verify the frozen split already staged in-project (strictly offline):
read -r DIGEST _ < "$DATA_DIR/ultrachat.sha256"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" verify "$DATA_DIR/ultrachat.json" "$DIGEST"

# Optional: re-freeze offline into a fresh scratch file outside the checkout from verified local shards:
# SCRATCH="/tmp/symon-repro-scratch"
# mkdir -p "$SCRATCH"
# HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" freeze "$SCRATCH/ultrachat.json" \
#   --shards-manifest "$DATA_DIR/shards_manifest.in-project.json"

# Launch a new isolated 100-step run into a NEW scratch directory outside the checkout:
OUT="/tmp/symon-repro-run-$(date +%Y%m%d-%H%M%S)"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" run "$DATA_DIR/ultrachat.json" "$DIGEST" "$BASE" "$OUT"
```

For a repeat run, **reuse the exact same frozen file and recorded checksum** into a second new directory outside the checkout:

```bash
read -r DIGEST _ < "$DATA_DIR/ultrachat.sha256"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" run "$DATA_DIR/ultrachat.json" "$DIGEST" "$BASE" "${OUT}-b"
```

## Evidence written as the run happens

- Before training: `manifest.json` records UTC start, full Git SHA, hashes of the relevant Python files, dataset and checkpoint hashes, seeds, split counts, exact CLI options, installed package versions and hardware/driver.
- During training: `training.log` records PyTorch/CUDA, step metrics, validation and samples. To watch the active run, tail this file from another terminal.
- At exit: `result.json` records completion or failure and hashes of the checkpoint files only on a proven 100-step finish. A killed process can leave a manifest and no receipt; treat it as incomplete, never as success.
- Record the two receipt paths, paired loss trajectories and fixed-prompt answers in the run log. Checkpoint file SHA is provenance; for exact repeatability compare model tensors, not just the serialization files. A GPU or software change requires a new receipt. Keep datasets, weights and raw logs out of Git; commit only a reviewed, sanitized result record. Do not export, promote or deploy from this run.
