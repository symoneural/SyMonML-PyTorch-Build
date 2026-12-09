# Reproducible 36k → chat SFT baseline

This is one isolated, 100-step replayable baseline, not a deployment or a claim of bit-for-bit cross-GPU parity. It initializes from the exact FineWeb 36k checkpoint. It never ingests private lessons, uses Alpaca, resumes old SFT state, changes serving, or commits checkpoints into Git.

Use a committed checkout of `main` on SYMON. Run the following **from the repo root**, using the already-qualified project Python environment. Keep the checkout fixed for both repeats. Outputs write into the **documented, gitignored, persistent ext4 in-project `runs/` directory** (`SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/...`, verified via `git check-ignore`), never into RAM-backed `/tmp` or tracked paths. The first step reads only the pinned public [UltraChat train_sft split](https://huggingface.co/datasets/HuggingFaceH4/ultrachat_200k/tree/8049631) (`8049631c405ae6576f93f445c6b8166f76f5505a`). It freezes 2,000 unique tokenized rows where exact tokenized initial prompt groups never cross the train/validation split. This is not a semantic deduplication or a locked final holdout.

```bash
set -e
cd /home/google/SymonStack
PY=".venv/bin/python"
RUNNER="SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py"
BASE="SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt"
DATA_DIR="SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k"
RUNS_DIR="SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k"
mkdir -p "$RUNS_DIR"

# Verify the frozen split already staged in-project (strictly offline):
read -r DIGEST _ < "$DATA_DIR/ultrachat.sha256"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" verify "$DATA_DIR/ultrachat.json" "$DIGEST"

# Optional: re-freeze offline into a new gitignored file under data/repro-36k/ from verified local shards.
# Note: re-freezing from shards_manifest.in-project.json reproduces identical train/val arrays (1889/111),
# with a new file SHA-256 because shards_manifest_sha256 is embedded in metadata — hash the new output file.
# HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" freeze "$DATA_DIR/ultrachat-refreeze.json" \
#   --shards-manifest "$DATA_DIR/shards_manifest.in-project.json"

# Launch a new isolated 100-step run into a NEW gitignored persistent directory under runs/repro-36k/:
OUT="$RUNS_DIR/replay-$(date +%Y%m%d-%H%M%S)"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" run "$DATA_DIR/ultrachat.json" "$DIGEST" "$BASE" "$OUT"
```

For a repeat run, **reuse the exact same frozen file and recorded checksum** into a second new directory under `$RUNS_DIR`:

```bash
read -r DIGEST _ < "$DATA_DIR/ultrachat.sha256"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 "$PY" "$RUNNER" run "$DATA_DIR/ultrachat.json" "$DIGEST" "$BASE" "${OUT}-b"
```

## Evidence written as the run happens

- Before training: `manifest.json` records UTC start, full Git SHA, hashes of the relevant Python files, dataset and checkpoint hashes, full dataset revision (`8049631c405ae6576f93f445c6b8166f76f5505a`), seeds, split counts, exact CLI options, installed package versions and hardware/driver.
- During training: `training.log` records PyTorch/CUDA, step metrics, validation and samples. To watch the active run, tail this file from another terminal.
- At exit: `result.json` records completion or failure and hashes of the checkpoint files only on a proven 100-step finish. A killed process can leave a manifest and no receipt; treat it as incomplete, never as success.
- Record the two receipt paths, paired loss trajectories and fixed-prompt answers in the run log. Checkpoint file SHA is provenance; for exact repeatability compare model tensors, not just the serialization files. A GPU or software change requires a new receipt. Keep datasets, weights and raw logs out of Git; commit only a reviewed, sanitized result record. Do not export, promote or deploy from this run.
