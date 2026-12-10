# `training/engines/bitnet_158/`

**Status:** `PLANNED_SCAFFOLD`

Isolated runtime slot for native 1.58-bit ternary (`{-1, 0, +1}`, `W1.58A8` `BitLinear`) models (`symon-2b-bit`, reference tier `microsoft/bitnet-b1.58-2B-4T`).

Kept separate from `transformer_torch` because ternary linear kernels and `bitnet.cpp` inference runtime require specialized CUDA/C++ builds rather than standard BF16 `nn.Linear`.
