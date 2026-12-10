# `training/engines/hybrid_mamba/`

**Status:** `PLANNED_SCAFFOLD`

Isolated runtime slot for Mamba-2 State-Space + Attention hybrid models (`symon-8b-flow`, reference tier `nvidia/Nemotron-H-8B-Base-8K`).

Kept separate from `transformer_torch` because Mamba-2 / causal-conv1d CUDA extensions pin specific PyTorch/CUDA toolchains and replace pure attention layers.
