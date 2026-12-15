# Pinned Upstream CUDA & Codec Reference Map

All upstream repositories live **read-only outside SymonStack Git** under `/home/google/nvidia-refs/` with provenance pins recorded under `/home/google/nvidia-refs/_pins/*.pin.json`.

## 1. Provenance Table (Acquired 2026-12-15)

| Repo | Local Path | Commit SHA | License (Verified Header) | License MD5 |
| :--- | :--- | :--- | :--- | :--- |
| `NVIDIA/cutlass` | `/home/google/nvidia-refs/cutlass` | `3608c7be74ef2b3e3710a14b732470a570fe33bb` | BSD-3-Clause (`LICENSE.txt`) | `3679ad320fc006721408b5482785a6f1` |
| `NVIDIA/cuda-samples` | `/home/google/nvidia-refs/cuda-samples` | `0ec046d5e99d7214cc8e9fbac2cc1e66f3019878` (`v13.5`) | BSD-3-Clause (`LICENSE`) | `bb28b97ff25ae39de442985ec577dbd8` |
| `NVIDIA/cccl` | `/home/google/nvidia-refs/cccl` | `29b3fb31a0b063faf480477ade891c8d12903c76` | Apache-2.0 w/ LLVM Exceptions (`LICENSE`) | `ec8653f47592a53a19803d8526d8dadc` |
| `NVIDIA/TransformerEngine` | `/home/google/nvidia-refs/TransformerEngine` | `208da57d4f3fb4c65b34361928a9ea01ed1de2bf` | Apache-2.0 (`LICENSE`) | `f9c299c77178ddec235a7548acf64d14` |
| `bitsandbytes-foundation/bitsandbytes` | `/home/google/nvidia-refs/bitsandbytes` | `43bbf8bdef94f0120dba1a7180fd4baa9e077f04` | MIT (`LICENSE`) | `901f6cd9846257b3a9c69dbd0a49caf1` |

## 2. Curated File Map by Symon Codec Sub-Problem

### A. Blackwell GeForce (`sm_120a`) Blockwise `FP8` & `CuTe` Warp Layouts (`cutlass`)
- **Blockwise `FP8` GeForce Blackwell GEMM (Primary Template):**
  - `/home/google/nvidia-refs/cutlass/examples/87_blackwell_geforce_gemm_blockwise/87a_blackwell_geforce_fp8_bf16_gemm_blockwise.cu`
  - `/home/google/nvidia-refs/cutlass/examples/87_blackwell_geforce_gemm_blockwise/87b_blackwell_geforce_fp8_bf16_gemm_groupwise.cu`
- **Blackwell GeForce `MXFP8` / `NVFP4` & Mixed-Dtype GEMM:**
  - `/home/google/nvidia-refs/cutlass/examples/79_blackwell_geforce_gemm/79c_blackwell_geforce_mixed_mxfp8_mxfp6_bf16_gemm.cu`
  - `/home/google/nvidia-refs/cutlass/examples/79_blackwell_geforce_gemm/79a_blackwell_geforce_nvfp4_bf16_gemm.cu`
  - `/home/google/nvidia-refs/cutlass/examples/86_blackwell_mixed_dtype_gemm/`
  - `/home/google/nvidia-refs/cutlass/examples/91_fp4_gemv/`
- **Low-Latency GQA Attention & Hardware Compute Partitioning (Green Contexts):**
  - `/home/google/nvidia-refs/cutlass/examples/93_blackwell_low_latency_gqa/`
  - `/home/google/nvidia-refs/cutlass/examples/95_blackwell_gemm_green_context/95_blackwell_gemm_green_context.cu`
- **CuTe Layout & Copy Primitives:**
  - `/home/google/nvidia-refs/cutlass/include/cute/arch/copy.hpp`
  - `/home/google/nvidia-refs/cutlass/include/cute/arch/copy_sm100_tma.hpp`

### B. Dedicated VRAM Arenas, Warp Shuffles & Minimal Kernels (`cuda-samples` v13.5)
- **VRAM Partition Pools & Stream-Ordered Allocation:**
  - `/home/google/nvidia-refs/cuda-samples/cpp/2_Concepts_and_Techniques/streamOrderedAllocation/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/2_Concepts_and_Techniques/streamOrderedAllocationIPC/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/graphMemoryNodes/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/graphMemoryFootprint/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/StreamPriorities/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/cudaCompressibleMemory/`
- **Warp-Friendly Coalesced Memory & `1×32` Reductions:**
  - `/home/google/nvidia-refs/cuda-samples/cpp/2_Concepts_and_Techniques/shfl_scan/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/2_Concepts_and_Techniques/reduction/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/6_Performance/transpose/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/9_CUDA_Tile/tileTranspose/`
- **Minimal Tensor Core GEMMs & CUDA Graphs:**
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/bf16TensorCoreGemm/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/immaTensorCoreGemm/`
  - `/home/google/nvidia-refs/cuda-samples/cpp/3_CUDA_Features/simpleCudaGraphs/`

### C. Warp/Block Primitive Headers (`cccl` / CUB)
- `/home/google/nvidia-refs/cccl/cub/cub/warp/warp_reduce.cuh` (`cub::WarpReduce` for 32-element horizontal block sums)
- `/home/google/nvidia-refs/cccl/cub/cub/warp/warp_load.cuh` (coalesced warp-striped & vectorized loads)
- `/home/google/nvidia-refs/cccl/cub/cub/warp/warp_exchange.cuh` (register-to-warp transpose/exchange)
- `/home/google/nvidia-refs/cccl/cub/cub/block/block_load.cuh` & `block_reduce.cuh`

### D. `FP8 E4M3` & Blockwise Encoder/Decoder Kernels (`TransformerEngine`)
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/fp8_blockwise/group_quantize_fp8_blockwise.cuh`
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/fp8_blockwise/group_dequantize_fp8_blockwise.cuh`
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/fp8/quantize_fp8.cuh`
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/fp8/dequantize_fp8.cuh`
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/mxfp8/quantize_mxfp8.cuh`
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/mxfp8/dequantize_mxfp8.cuh`
- `/home/google/nvidia-refs/TransformerEngine/transformer_engine/common/cast/mxfp8/dequantize_mxfp8_cutedsl.cuh`

### E. Blockwise Lookup-Table & Custom C-ABI Codec Pattern (`bitsandbytes`)
- `/home/google/nvidia-refs/bitsandbytes/csrc/kernels.cu` (blockwise quantize/dequantize + codebook LUT kernels)
- `/home/google/nvidia-refs/bitsandbytes/csrc/ops.cu` (dispatch wrappers & CUDA stream binding)
- `/home/google/nvidia-refs/bitsandbytes/csrc/pythonInterface.cpp` (clean C-ABI entrypoints for Python/ctypes/PyTorch)

## 3. Excluded Repos (Intentionally Omitted)
`NVIDIA/makani` (weather), `NVIDIA/nvvl` (legacy video loader), `NVIDIA/example-slang-ml-kernels` (shader demos), `NVIDIA/cuml` (tabular scikit-learn), `NVIDIA/tensorflow` / `NVIDIA/xla_staging` (wrong framework), `NVIDIA/data-science-blueprints` (archived), `NVIDIA/warp` (physics/robotics simulator — name trap, unrelated to CUDA warp GEMM layout).
