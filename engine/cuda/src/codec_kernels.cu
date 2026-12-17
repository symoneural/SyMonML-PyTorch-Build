#include "symon_cuda/kernels.hpp"
#include "symon_cuda/format.hpp"
#include "symon_cuda/nvtx_scope.hpp"

#include <cmath>
#include <cuda_fp8.h>

namespace symon::cuda {

namespace {

constexpr uint32_t kWarpSize = 32u;
constexpr uint32_t kEncodeWarpsPerBlock = 4u;
constexpr uint32_t kGemvWarpsPerBlock = 4u;
// Blackwell sm_120 supports 48 concurrent warps/SM -> 12 blocks x 4 warps/block = 100% occupancy.
constexpr uint32_t kEncodeThreadsPerBlock = kEncodeWarpsPerBlock * kWarpSize;
constexpr uint32_t kGemvThreadsPerBlock = kGemvWarpsPerBlock * kWarpSize;

__device__ __forceinline__ float warp_reduce_max(float v) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        v = fmaxf(v, __shfl_xor_sync(0xFFFFFFFFu, v, offset));
    }
    return v;
}

__device__ __forceinline__ float warp_reduce_sum(float v) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        v += __shfl_down_sync(0xFFFFFFFFu, v, offset);
    }
    return v;
}

// PTX ISA 9.5 §9.7.10.21 createpolicy: explicit per-instruction L2 eviction policies
// (usable on 128-bit/32-bit loads via .L2::cache_hint on sm_80+/sm_120a).
__device__ __forceinline__ uint64_t make_l2_evict_first_policy() {
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 800)
    uint64_t policy = 0;
    asm("createpolicy.fractional.L2::evict_first.b64 %0, 1.0;" : "=l"(policy));
    return policy;
#else
    return 0;
#endif
}

__device__ __forceinline__ uint64_t make_l2_evict_last_policy() {
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 800)
    uint64_t policy = 0;
    asm("createpolicy.fractional.L2::evict_last.b64 %0, 1.0;" : "=l"(policy));
    return policy;
#else
    return 0;
#endif
}

// Blackwell sm_100+/sm_120a PTX ISA 9.5 §9.7.10.9 cache-streaming loads for single-use weight matrices:
// bypass L1 allocation, evict-first in L2 via cache_hint, and prefetch 256B ahead so streaming weights
// never evict hot activation vectors from L1 or L2.
__device__ __forceinline__ uint4 ld_global_stream_u128(const uint4* ptr, uint64_t l2_policy) {
    uint4 v;
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 1000)
    asm volatile(
        "ld.global.nc.L1::no_allocate.L2::cache_hint.L2::256B.v4.b32 {%0, %1, %2, %3}, [%4], %5;"
        : "=r"(v.x), "=r"(v.y), "=r"(v.z), "=r"(v.w)
        : "l"(ptr), "l"(l2_policy));
#else
    (void)l2_policy;
    v = __ldcs(ptr);
#endif
    return v;
}

__device__ __forceinline__ uint32_t ld_global_stream_u32(const uint32_t* ptr, uint64_t l2_policy) {
    uint32_t v;
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 1000)
    asm volatile(
        "ld.global.nc.L1::no_allocate.L2::cache_hint.L2::256B.b32 %0, [%1], %2;"
        : "=r"(v)
        : "l"(ptr), "l"(l2_policy));
#else
    (void)l2_policy;
    v = __ldcs(ptr);
#endif
    return v;
}

__device__ __forceinline__ uint8_t ld_global_stream_u8(const uint8_t* ptr, uint64_t l2_policy) {
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 1000)
    uint32_t v;
    asm volatile(
        "ld.global.nc.L1::no_allocate.L2::cache_hint.u8 %0, [%1], %2;"
        : "=r"(v)
        : "l"(ptr), "l"(l2_policy));
    return static_cast<uint8_t>(v);
#else
    (void)l2_policy;
    return __ldcs(ptr);
#endif
}

// Persisting L1 + L2 read-only load for repeatedly accessed activation vector x[].
__device__ __forceinline__ float4 ld_global_persist_f32x4(const float4* ptr, uint64_t l2_policy) {
    float4 v;
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 1000)
    asm volatile(
        "ld.global.nc.L1::evict_last.L2::cache_hint.v4.f32 {%0, %1, %2, %3}, [%4], %5;"
        : "=f"(v.x), "=f"(v.y), "=f"(v.z), "=f"(v.w)
        : "l"(ptr), "l"(l2_policy));
#else
    (void)l2_policy;
    v = __ldg(ptr);
#endif
    return v;
}

// Packed Blackwell FP8x2 -> FP16x2 -> FP32x2 dot product (half the cvt instructions vs scalar).
__device__ __forceinline__ float dot_fp8x4_f32x4(uint32_t w_pack, float4 xv) {
    const __nv_fp8x2_storage_t lo = static_cast<__nv_fp8x2_storage_t>(w_pack & 0xFFFFu);
    const __nv_fp8x2_storage_t hi = static_cast<__nv_fp8x2_storage_t>(w_pack >> 16);
    const float2 w01 = __half22float2(__nv_cvt_fp8x2_to_halfraw2(lo, __NV_E4M3));
    const float2 w23 = __half22float2(__nv_cvt_fp8x2_to_halfraw2(hi, __NV_E4M3));
    return fmaf(w01.x, xv.x, fmaf(w01.y, xv.y, fmaf(w23.x, xv.z, w23.y * xv.w)));
}

// 1 warp encodes one 1x32 horizontal block along K into FP8 E4M3 weights[] + UE8M0 scales[].
// Uses 19 regs -> 12 blocks x 4 warps = 48 warps/SM (100% Blackwell sm_120 occupancy).
__global__ void __launch_bounds__(kEncodeThreadsPerBlock, 12)
encode_mxfp8_kernel(const float* __restrict__ w_in,
                    uint8_t* __restrict__ w_out,
                    uint8_t* __restrict__ scales_out,
                    uint32_t rows,
                    uint32_t cols,
                    uint32_t cols_pad,
                    uint32_t k_blocks) {
    const uint64_t warp_id =
        (static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x) / kWarpSize;
    const uint32_t lane = threadIdx.x & (kWarpSize - 1u);
    const uint64_t total_blocks = static_cast<uint64_t>(rows) * k_blocks;
    if (warp_id >= total_blocks) {
        return;
    }

    const uint64_t row = warp_id / k_blocks;
    const uint32_t blk = static_cast<uint32_t>(warp_id - row * k_blocks);
    const uint32_t col = blk * kBlockSizeK + lane;

    const float val = (col < cols) ? __ldg(w_in + static_cast<size_t>(row) * cols + col) : 0.0f;
    const float amax = warp_reduce_max(fabsf(val));

    uint8_t scale_byte = 0u;
    if (lane == 0u) {
        scale_byte = ue8m0_from_amax(amax);
        scales_out[static_cast<size_t>(row) * k_blocks + blk] = scale_byte;
    }
    scale_byte = static_cast<uint8_t>(__shfl_sync(0xFFFFFFFFu, static_cast<uint32_t>(scale_byte), 0));

    uint8_t q_byte = 0u;
    if (col < cols && amax > 0.0f) {
        const float inv_scale = 1.0f / ue8m0_to_float(scale_byte);
        q_byte = static_cast<uint8_t>(
            __nv_cvt_float_to_fp8(val * inv_scale, __NV_SATFINITE, __NV_E4M3));
    }
    w_out[static_cast<size_t>(row) * cols_pad + col] = q_byte;
}

// Coalesced Blackwell sm_120a register-decode GEMV: 1 warp per output row.
// Main loop loads 512 contiguous bytes per warp (32 lanes x uint4 = 16 MXFP8 1x32 blocks)
// using streaming L1::no_allocate + L2::evict_first + L2::256B weight loads and persisting
// L1::evict_last + L2::evict_last activation loads, decoding 16 FP8 weights per single UE8M0 scale.
__global__ void __launch_bounds__(kGemvThreadsPerBlock, 8)
gemv_mxfp8_f32_kernel(const uint8_t* __restrict__ w_fp8,
                      const uint8_t* __restrict__ scales_ue8m0,
                      const float* __restrict__ x,
                      float* __restrict__ y,
                      uint32_t rows,
                      uint32_t cols,
                      uint32_t cols_pad,
                      uint32_t k_blocks) {
    const uint32_t warp_in_block = threadIdx.x / kWarpSize;
    const uint32_t lane = threadIdx.x & (kWarpSize - 1u);
    const uint32_t row = blockIdx.x * kGemvWarpsPerBlock + warp_in_block;
    if (row >= rows) {
        return;
    }

    const uint8_t* row_w = w_fp8 + static_cast<size_t>(row) * cols_pad;
    const uint8_t* row_s = scales_ue8m0 + static_cast<size_t>(row) * k_blocks;
    const uint64_t l2_stream = make_l2_evict_first_policy();
    const uint64_t l2_persist = make_l2_evict_last_policy();

    float acc = 0.0f;
    uint32_t col_cursor = 0u;

    // Fast path: full 512-element (16-block) chunks guaranteed strictly inside `cols`.
    // 2 lanes share each 1x32 block (each lane processes 16 contiguous FP8 weights under 1 scale).
    const bool aligned16 = ((reinterpret_cast<uintptr_t>(row_w) & 15u) == 0u) &&
                           ((reinterpret_cast<uintptr_t>(x) & 15u) == 0u);
    if (aligned16) {
        const uint32_t fast512_end = (cols / 512u) * 512u;
        const uint32_t blk_in_512 = lane >> 1;  // 0..15
        for (uint32_t col_base = 0u; col_base < fast512_end; col_base += 512u) {
            const uint32_t col = col_base + lane * 16u;
            const uint4 w16 = ld_global_stream_u128(reinterpret_cast<const uint4*>(row_w + col), l2_stream);
            const float4 x0 = ld_global_persist_f32x4(reinterpret_cast<const float4*>(x + col + 0u), l2_persist);
            const float4 x1 = ld_global_persist_f32x4(reinterpret_cast<const float4*>(x + col + 4u), l2_persist);
            const float4 x2 = ld_global_persist_f32x4(reinterpret_cast<const float4*>(x + col + 8u), l2_persist);
            const float4 x3 = ld_global_persist_f32x4(reinterpret_cast<const float4*>(x + col + 12u), l2_persist);

            const uint32_t blk_idx = (col_base / kBlockSizeK) + blk_in_512;
            const float scale = ue8m0_to_float(ld_global_stream_u8(row_s + blk_idx, l2_stream));

            const float dot16 = (dot_fp8x4_f32x4(w16.x, x0) + dot_fp8x4_f32x4(w16.y, x1)) +
                                (dot_fp8x4_f32x4(w16.z, x2) + dot_fp8x4_f32x4(w16.w, x3));
            acc = fmaf(dot16, scale, acc);
        }
        col_cursor = fast512_end;
    }

    // Medium path: remaining full 128-element (4-block) chunks strictly inside `cols`.
    // 8 lanes share each 1x32 block (4 contiguous FP8 elements per lane).
    const uint32_t sub_blk = lane >> 3;  // 0..3
    const uint32_t sub_vec = lane & 7u;  // 0..7
    const uint32_t fast128_end = (cols / 128u) * 128u;
    if (aligned16) {
        for (uint32_t col_base = col_cursor; col_base < fast128_end; col_base += 128u) {
            const uint32_t col = col_base + lane * 4u;
            const uint32_t w4 = ld_global_stream_u32(reinterpret_cast<const uint32_t*>(row_w + col), l2_stream);
            const float4 x4 = ld_global_persist_f32x4(reinterpret_cast<const float4*>(x + col), l2_persist);

            const uint32_t blk_idx = (col_base / kBlockSizeK) + sub_blk;
            const float scale = ue8m0_to_float(ld_global_stream_u8(row_s + blk_idx, l2_stream));
            acc = fmaf(dot_fp8x4_f32x4(w4, x4), scale, acc);
        }
        col_cursor = fast128_end;
    }

    // Safe tail path: handles remaining columns [col_cursor .. cols) with per-element masking
    // so padded weight zeros never touch out-of-bounds or NaN activation tail memory.
    const bool aligned4 = ((reinterpret_cast<uintptr_t>(row_w) & 3u) == 0u);
    for (uint32_t col_base = col_cursor; col_base < cols_pad; col_base += 128u) {
        const uint32_t blk_idx = (col_base / kBlockSizeK) + sub_blk;
        if (blk_idx < k_blocks) {
            const uint32_t col = col_base + sub_blk * kBlockSizeK + sub_vec * 4u;
            uint32_t w4 = 0u;
            if (aligned4) {
                w4 = ld_global_stream_u32(reinterpret_cast<const uint32_t*>(row_w + col), l2_stream);
            } else {
                w4 = static_cast<uint32_t>(row_w[col + 0u]) |
                     (static_cast<uint32_t>(row_w[col + 1u]) << 8) |
                     (static_cast<uint32_t>(row_w[col + 2u]) << 16) |
                     (static_cast<uint32_t>(row_w[col + 3u]) << 24);
            }
            const float scale = ue8m0_to_float(ld_global_stream_u8(row_s + blk_idx, l2_stream));

            const float2 w01 = __half22float2(__nv_cvt_fp8x2_to_halfraw2(
                static_cast<__nv_fp8x2_storage_t>(w4 & 0xFFFFu), __NV_E4M3));
            const float2 w23 = __half22float2(__nv_cvt_fp8x2_to_halfraw2(
                static_cast<__nv_fp8x2_storage_t>(w4 >> 16), __NV_E4M3));

            float dot4 = 0.0f;
            if (col + 0u < cols) dot4 = fmaf(w01.x, __ldg(x + col + 0u), dot4);
            if (col + 1u < cols) dot4 = fmaf(w01.y, __ldg(x + col + 1u), dot4);
            if (col + 2u < cols) dot4 = fmaf(w23.x, __ldg(x + col + 2u), dot4);
            if (col + 3u < cols) dot4 = fmaf(w23.y, __ldg(x + col + 3u), dot4);
            acc = fmaf(dot4, scale, acc);
        }
    }

    acc = warp_reduce_sum(acc);
    if (lane == 0u) {
        y[row] = acc;
    }
}

}  // namespace

cudaError_t launch_encode_mxfp8(const float* d_weights_f32,
                                uint8_t* d_weights_fp8,
                                uint8_t* d_scales_ue8m0,
                                uint32_t rows,
                                uint32_t cols,
                                cudaStream_t stream) {
    if (!d_weights_f32 || !d_weights_fp8 || !d_scales_ue8m0 || rows == 0 || cols == 0) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.encode_mxfp8");
    const uint32_t cols_pad = pad_k(cols);
    const uint32_t k_blocks = cols_pad / kBlockSizeK;
    const uint32_t total_blocks = rows * k_blocks;
    const dim3 block(kEncodeWarpsPerBlock * kWarpSize);
    const dim3 grid((total_blocks + kEncodeWarpsPerBlock - 1u) / kEncodeWarpsPerBlock);
    encode_mxfp8_kernel<<<grid, block, 0, stream>>>(
        d_weights_f32, d_weights_fp8, d_scales_ue8m0, rows, cols, cols_pad, k_blocks);
    return cudaGetLastError();
}

cudaError_t launch_gemv_mxfp8_f32(const uint8_t* d_weights_fp8,
                                  const uint8_t* d_scales_ue8m0,
                                  const float* d_x,
                                  float* d_y,
                                  uint32_t rows,
                                  uint32_t cols,
                                  cudaStream_t stream) {
    if (!d_weights_fp8 || !d_scales_ue8m0 || !d_x || !d_y || rows == 0 || cols == 0) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.gemv_mxfp8_f32");
    const uint32_t cols_pad = pad_k(cols);
    const uint32_t k_blocks = cols_pad / kBlockSizeK;
    const dim3 block(kGemvWarpsPerBlock * kWarpSize);
    const dim3 grid((rows + kGemvWarpsPerBlock - 1u) / kGemvWarpsPerBlock);
    gemv_mxfp8_f32_kernel<<<grid, block, 0, stream>>>(
        d_weights_fp8, d_scales_ue8m0, d_x, d_y, rows, cols, cols_pad, k_blocks);
    return cudaGetLastError();
}

}  // namespace symon::cuda
