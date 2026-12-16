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

// 1 warp encodes one 1x32 horizontal block along K into FP8 E4M3 weights[] + UE8M0 scales[].
__global__ void encode_mxfp8_kernel(const float* __restrict__ w_in,
                                    uint8_t* __restrict__ w_out,
                                    uint8_t* __restrict__ scales_out,
                                    uint32_t rows,
                                    uint32_t cols,
                                    uint32_t cols_pad,
                                    uint32_t k_blocks) {
    const uint32_t warp_id = (blockIdx.x * blockDim.x + threadIdx.x) / kWarpSize;
    const uint32_t lane = threadIdx.x & (kWarpSize - 1u);
    const uint32_t total_blocks = rows * k_blocks;
    if (warp_id >= total_blocks) {
        return;
    }

    const uint32_t row = warp_id / k_blocks;
    const uint32_t blk = warp_id - row * k_blocks;
    const uint32_t col = blk * kBlockSizeK + lane;

    const float val = (col < cols) ? w_in[static_cast<size_t>(row) * cols + col] : 0.0f;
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
// Each iteration loads 128 contiguous bytes (32 lanes x uchar4 = 4 MXFP8 1x32 blocks = 1 GDDR7 cache line).
__global__ void gemv_mxfp8_f32_kernel(const uint8_t* __restrict__ w_fp8,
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

    // 8 lanes share each 1x32 block (each lane processes 4 contiguous FP8 elements).
    const uint32_t sub_blk = lane >> 3;   // 0..3
    const uint32_t sub_vec = lane & 7u;   // 0..7

    float acc = 0.0f;

    // Fast path: full 128-element (4-block) chunks guaranteed strictly inside `cols`.
    const uint32_t full_chunks_end = (cols / 128u) * 128u;
    for (uint32_t col_base = 0u; col_base < full_chunks_end; col_base += 128u) {
        const uint32_t col = col_base + lane * 4u;
        const uchar4 w4 = *reinterpret_cast<const uchar4*>(row_w + col);
        const float4 x4 = *reinterpret_cast<const float4*>(x + col);

        const uint32_t blk_idx = (col_base / kBlockSizeK) + sub_blk;
        const float scale = ue8m0_to_float(row_s[blk_idx]);

        const float w0 = __half2float(__nv_cvt_fp8_to_halfraw(w4.x, __NV_E4M3));
        const float w1 = __half2float(__nv_cvt_fp8_to_halfraw(w4.y, __NV_E4M3));
        const float w2 = __half2float(__nv_cvt_fp8_to_halfraw(w4.z, __NV_E4M3));
        const float w3 = __half2float(__nv_cvt_fp8_to_halfraw(w4.w, __NV_E4M3));

        const float dot4 = fmaf(w0, x4.x, fmaf(w1, x4.y, fmaf(w2, x4.z, w3 * x4.w)));
        acc = fmaf(dot4, scale, acc);
    }

    // Safe tail path: handles remaining columns [full_chunks_end .. cols) with per-element masking
    // so padded weight zeros never touch out-of-bounds or NaN activation tail memory.
    for (uint32_t col_base = full_chunks_end; col_base < cols_pad; col_base += 128u) {
        const uint32_t blk_idx = (col_base / kBlockSizeK) + sub_blk;
        if (blk_idx < k_blocks) {
            const uint32_t col = col_base + sub_blk * kBlockSizeK + sub_vec * 4u;
            const uchar4 w4 = *reinterpret_cast<const uchar4*>(row_w + col);
            const float scale = ue8m0_to_float(row_s[blk_idx]);

            float dot4 = 0.0f;
            if (col + 0u < cols) {
                dot4 = fmaf(__half2float(__nv_cvt_fp8_to_halfraw(w4.x, __NV_E4M3)), x[col + 0u], dot4);
            }
            if (col + 1u < cols) {
                dot4 = fmaf(__half2float(__nv_cvt_fp8_to_halfraw(w4.y, __NV_E4M3)), x[col + 1u], dot4);
            }
            if (col + 2u < cols) {
                dot4 = fmaf(__half2float(__nv_cvt_fp8_to_halfraw(w4.z, __NV_E4M3)), x[col + 2u], dot4);
            }
            if (col + 3u < cols) {
                dot4 = fmaf(__half2float(__nv_cvt_fp8_to_halfraw(w4.w, __NV_E4M3)), x[col + 3u], dot4);
            }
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
