#!/usr/bin/env bash
# Step 1E / 1G: Tiny Transformer (10.75M params) on TinyShakespeare (char-level)
# Config: D_MODEL=384, N_HEADS=6, N_LAYERS=6, CONTEXT_LEN=256, BATCH_SIZE=64, MAX_STEPS=2500
# Verified: ~1,602 MB PyTorch (~2,114 MiB nvidia-smi), ~830k-846k chars/s compiled, best val_loss 1.493

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

source .venv/bin/activate
python -u step1_tiny_transformer.py "$@"
