#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. CUDA Compiler (nvcc) ==="
if ! command -v nvcc >/dev/null 2>&1; then
  echo "ERROR: nvcc not found on PATH" >&2
  exit 1
fi
nvcc --version | grep -E 'release|Build'

echo "=== 2. GPU & Live VRAM (MiB) ==="
nvidia-smi --query-gpu=name,compute_cap,memory.total,memory.used,memory.free --format=csv

echo "=== 3. Pinned Upstream Reference Trees ==="
REF_ROOT="/home/google/nvidia-refs"
PIN_SCRIPT="/home/google/.agents/skills/source-pin/scripts/pin.py"
for comp in cutlass cuda-samples cccl TransformerEngine bitsandbytes; do
  pin_file="${REF_ROOT}/_pins/${comp}.pin.json"
  if [ ! -f "$pin_file" ]; then
    echo "ERROR: Missing pin file: $pin_file" >&2
    exit 1
  fi
  python3 "$PIN_SCRIPT" check "$pin_file" --tree "${REF_ROOT}/${comp}" >/dev/null
  echo "PIN OK: ${comp}"
done

echo "=== 4. Curated Key Reference Paths ==="
for p in \
  "${REF_ROOT}/cutlass/examples/87_blackwell_geforce_gemm_blockwise/87a_blackwell_geforce_fp8_bf16_gemm_blockwise.cu" \
  "${REF_ROOT}/cutlass/examples/79_blackwell_geforce_gemm/79c_blackwell_geforce_mixed_mxfp8_mxfp6_bf16_gemm.cu" \
  "${REF_ROOT}/cutlass/examples/95_blackwell_gemm_green_context/95_blackwell_gemm_green_context.cu" \
  "${REF_ROOT}/cuda-samples/cpp/2_Concepts_and_Techniques/streamOrderedAllocation" \
  "${REF_ROOT}/cuda-samples/cpp/2_Concepts_and_Techniques/shfl_scan" \
  "${REF_ROOT}/cccl/cub/cub/warp/warp_reduce.cuh" \
  "${REF_ROOT}/TransformerEngine/transformer_engine/common/cast/fp8_blockwise/group_quantize_fp8_blockwise.cuh" \
  "${REF_ROOT}/bitsandbytes/csrc/kernels.cu"; do
  if [ ! -e "$p" ]; then
    echo "ERROR: Missing expected reference path: $p" >&2
    exit 1
  fi
done
echo "ALL_KEY_REFERENCES_PRESENT"
