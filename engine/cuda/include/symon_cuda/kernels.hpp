#pragma once

#include <cstdint>

#include <cuda_runtime.h>

namespace symon::cuda {

// Piece #1/#3: Encode FP32 weights [rows, cols] into Symon MXFP8 (FP8 E4M3 weights + UE8M0 1x32 scales).
// Padded columns [cols .. cols_pad-1] are written as exact zero (0x00).
cudaError_t launch_encode_mxfp8(const float* d_weights_f32,
                                uint8_t* d_weights_fp8,
                                uint8_t* d_scales_ue8m0,
                                uint32_t rows,
                                uint32_t cols,
                                cudaStream_t stream = nullptr);

// Piece #3: Fused register-level MXFP8 decode + GEMV: y[rows] = W[rows, cols] * x[cols].
// Coalesced 128-byte warp loads (32 lanes x uchar4). Activation tail past `cols` is masked so
// padded zero weights never multiply uninitialized or NaN tail memory.
cudaError_t launch_gemv_mxfp8_f32(const uint8_t* d_weights_fp8,
                                  const uint8_t* d_scales_ue8m0,
                                  const float* d_x,
                                  float* d_y,
                                  uint32_t rows,
                                  uint32_t cols,
                                  cudaStream_t stream = nullptr);

// Core transformer building blocks on Blackwell sm_120a (FP32 compute, warp-reduced).
cudaError_t launch_rmsnorm_f32(const float* d_x,
                               const float* d_weight,
                               float* d_out,
                               uint32_t rows,
                               uint32_t dim,
                               float eps,
                               cudaStream_t stream = nullptr);

cudaError_t launch_swiglu_f32(const float* d_gate,
                              const float* d_up,
                              float* d_out,
                              uint32_t n,
                              cudaStream_t stream = nullptr);

// Half-split RoPE (Qwen/Llama NeoX convention) applied in-place across [num_heads, head_dim].
cudaError_t launch_rope_f32(float* d_qk,
                            uint32_t num_heads,
                            uint32_t head_dim,
                            uint32_t pos,
                            float theta_base,
                            cudaStream_t stream = nullptr);

}  // namespace symon::cuda
