#include "symon_cuda/kernels.hpp"
#include "symon_cuda/nvtx_scope.hpp"

#include <cmath>

namespace symon::cuda {

namespace {

constexpr uint32_t kWarpSize = 32u;
constexpr uint32_t kRmsBlockThreads = 256u;

__device__ __forceinline__ float warp_sum(float v) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        v += __shfl_down_sync(0xFFFFFFFFu, v, offset);
    }
    return v;
}

__global__ void rmsnorm_f32_kernel(const float* __restrict__ x,
                                   const float* __restrict__ weight,
                                   float* __restrict__ out,
                                   uint32_t dim,
                                   float eps) {
    const uint32_t row = blockIdx.x;
    const float* x_row = x + static_cast<size_t>(row) * dim;
    float* out_row = out + static_cast<size_t>(row) * dim;

    float sum_sq = 0.0f;
    for (uint32_t i = threadIdx.x; i < dim; i += blockDim.x) {
        const float v = x_row[i];
        sum_sq = fmaf(v, v, sum_sq);
    }

    __shared__ float smem[kRmsBlockThreads / kWarpSize];
    const uint32_t warp_id = threadIdx.x / kWarpSize;
    const uint32_t lane = threadIdx.x & (kWarpSize - 1u);

    float wsum = warp_sum(sum_sq);
    if (lane == 0u) {
        smem[warp_id] = wsum;
    }
    __syncthreads();

    float total_sq = 0.0f;
    if (warp_id == 0u) {
        const uint32_t num_warps = blockDim.x / kWarpSize;
        total_sq = (lane < num_warps) ? smem[lane] : 0.0f;
        total_sq = warp_sum(total_sq);
        if (lane == 0u) {
            smem[0] = rsqrtf(total_sq / static_cast<float>(dim) + eps);
        }
    }
    __syncthreads();

    const float inv_rms = smem[0];
    for (uint32_t i = threadIdx.x; i < dim; i += blockDim.x) {
        const float w = (weight != nullptr) ? weight[i] : 1.0f;
        out_row[i] = x_row[i] * inv_rms * w;
    }
}

__global__ void swiglu_f32_kernel(const float* __restrict__ gate,
                                  const float* __restrict__ up,
                                  float* __restrict__ out,
                                  uint32_t n) {
    const uint32_t idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx >= n) {
        return;
    }
    const float g = gate[idx];
    const float silu = g / (1.0f + expf(-g));
    out[idx] = silu * up[idx];
}

__global__ void rope_f32_kernel(float* __restrict__ qk,
                                uint32_t num_heads,
                                uint32_t head_dim,
                                uint32_t pos,
                                float theta_base) {
    const uint32_t half_dim = head_dim / 2u;
    const uint32_t pair_idx = blockIdx.x * blockDim.x + threadIdx.x;
    const uint32_t total_pairs = num_heads * half_dim;
    if (pair_idx >= total_pairs) {
        return;
    }

    const uint32_t head = pair_idx / half_dim;
    const uint32_t d = pair_idx - head * half_dim;

    const float exponent = -2.0f * static_cast<float>(d) / static_cast<float>(head_dim);
    const float freq = powf(theta_base, exponent);
    const float angle = static_cast<float>(pos) * freq;
    float s = 0.0f;
    float c = 0.0f;
    sincosf(angle, &s, &c);

    float* head_ptr = qk + static_cast<size_t>(head) * head_dim;
    const float x0 = head_ptr[d];
    const float x1 = head_ptr[d + half_dim];
    head_ptr[d] = x0 * c - x1 * s;
    head_ptr[d + half_dim] = x0 * s + x1 * c;
}

}  // namespace

cudaError_t launch_rmsnorm_f32(const float* d_x,
                               const float* d_weight,
                               float* d_out,
                               uint32_t rows,
                               uint32_t dim,
                               float eps,
                               cudaStream_t stream) {
    if (!d_x || !d_out || rows == 0 || dim == 0) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.rmsnorm_f32");
    rmsnorm_f32_kernel<<<rows, kRmsBlockThreads, 0, stream>>>(d_x, d_weight, d_out, dim, eps);
    return cudaGetLastError();
}

cudaError_t launch_swiglu_f32(const float* d_gate,
                              const float* d_up,
                              float* d_out,
                              uint32_t n,
                              cudaStream_t stream) {
    if (!d_gate || !d_up || !d_out || n == 0) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.swiglu_f32");
    constexpr uint32_t kThreads = 256u;
    const uint32_t blocks = (n + kThreads - 1u) / kThreads;
    swiglu_f32_kernel<<<blocks, kThreads, 0, stream>>>(d_gate, d_up, d_out, n);
    return cudaGetLastError();
}

cudaError_t launch_rope_f32(float* d_qk,
                            uint32_t num_heads,
                            uint32_t head_dim,
                            uint32_t pos,
                            float theta_base,
                            cudaStream_t stream) {
    if (!d_qk || num_heads == 0 || head_dim == 0 || (head_dim & 1u) != 0u) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.rope_f32");
    const uint32_t total_pairs = num_heads * (head_dim / 2u);
    constexpr uint32_t kThreads = 256u;
    const uint32_t blocks = (total_pairs + kThreads - 1u) / kThreads;
    rope_f32_kernel<<<blocks, kThreads, 0, stream>>>(d_qk, num_heads, head_dim, pos, theta_base);
    return cudaGetLastError();
}

}  // namespace symon::cuda
