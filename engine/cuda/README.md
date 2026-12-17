# `engine/cuda/` — First-Party Symon Blackwell (`sm_120a`) CUDA Engine

First-party C++20 / CUDA 13.4 inference foundation built directly on NVIDIA primitives (`libcudart`, `libcublasLt`, `cuda_fp8.h`, CUDA Graphs, optional header-only NVTX3), providing Yocto's `virtual/symon-engine` slot (`symon-engine-cuda_0.1.0.bb`) alongside legacy `engine/cpp/` (`llama.cpp`).

> **Control-Plane Storage Boundary:** The Python control plane (`shared/storage/weight_checkout.py`, `scripts/weight_checkout.py`, and `engine/api/hooks/minio_hook.py`) handles checked-out MinIO -> local NVMe weight leases, SHA-256 verification, and tamper-evident check-in audit trails first. `engine/cuda/` strictly reads local filesystem paths (`load_mxfp8_file`) with zero S3, MinIO, or network dependencies (`libsymon_cuda.so` links strictly `libcudart.so.13`).

## Six-Piece Engine Roadmap

| Piece | Scope | Status |
| :--- | :--- | :--- |
| **1. Weight Format & Loader** | Symon MXFP8 v1 (`SM8M`): `FP8 E4M3` (`1 weight/byte`), `1×32` `K` blocks, single-level `UE8M0` scale (`+3.125%` VRAM, native Blackwell `cvt.rp.satfinite.ue8m0x2.f32`), separate 128B-aligned `weights[]` + `scales[]`, Slice-by-4 IEEE 802.3 CRC32 binary I/O | **Implemented & verified** (`format.hpp`, `format_io.cpp`) |
| **2. Tokenizer** | Minimal BPE / GGUF vocab loader | Next milestone |
| **3. Blackwell `sm_120a` Kernels** | GPU MXFP8 encoder, coalesced 512B/warp (`uint4`) register-decode GEMV with PTX 8.8 streaming L1/L2 eviction + 256B prefetch + packed `FP8x2` decode (NaN-tail safe), 128-bit vectorized RMSNorm & SwiGLU, `exp2f` half-split RoPE, fixed-budget 4-partition VRAM arena + L2 persisting cache window control | **Implemented & verified** (`codec_kernels.cu`, `core_kernels.cu`, `vram_arena.cu`) |
| **4. KV Cache & Attention** | Partition-backed `Auxiliary` KV cache (128-bit `float4` append) + streaming online-softmax GQA single-token decode (coalesced 128-bit `float4` path for `d=128/256` + generic fallback, `O(1)` shared mem, CUDA Graph capturable) | **Implemented** (`kv_cache.hpp`, `kv_cache.cu`) |
| **5. Decode Graph Loop** | Full multi-layer CUDA Graph capture & parameter update (micro-graph proven in `symon-cuda-bench`) | Micro-graph verified |
| **6. Sampler & IPC Surface** | Top-k/top-p/temperature sampler + NDJSON `stdio` / OpenAI-compatible loop | Next milestone |

## Build, Verify & Profile (RTX 5070 Ti / CUDA 13.4)

```bash
cmake -S engine/cuda -B engine/cuda/build \
  -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc \
  -DCMAKE_CUDA_ARCHITECTURES=120a
cmake --build engine/cuda/build -j
./engine/cuda/build/symon-cuda-bench --bench

# NVIDIA Compute Sanitizer (memory & race check)
compute-sanitizer --tool memcheck ./engine/cuda/build/symon-cuda-bench

# NVIDIA Nsight Compute kernel roofline (single GEMV launch)
ncu --kernel-name gemv_mxfp8_f32_kernel --launch-count 1 \
  ./engine/cuda/build/symon-cuda-bench --bench-only --iters 10
```
