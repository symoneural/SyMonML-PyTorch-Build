#include "symon_cuda/kernels.hpp"
#include "symon_cuda/nvtx_scope.hpp"

#include <cmath>
#include <cstdint>

namespace symon::cuda {

namespace {

constexpr uint32_t kWarpSize = 32u;
constexpr uint32_t kCoreBlockThreads = 256u;
// Blackwell sm_120 supports 48 warps/SM -> 6 blocks x 8 warps/block = 100% SM warp occupancy.
constexpr uint32_t kCoreMinBlocksPerSm = 6u;

__host__ __device__ __forceinline__ bool is_16b_aligned(const void* ptr) {
    return (reinterpret_cast<uintptr_t>(ptr) & 15u) == 0u;
}

__device__ __forceinline__ float warp_sum(float v) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        v += __shfl_down_sync(0xFFFFFFFFu, v, offset);
    }
    return v;
}

__device__ __forceinline__ float silu_mul(float g, float u) {
    return (g / (1.0f + expf(-g))) * u;
}

__global__ void __launch_bounds__(kCoreBlockThreads, kCoreMinBlocksPerSm)
rmsnorm_f32_kernel(const float* __restrict__ x,
                   const float* __restrict__ weight,
                   float* __restrict__ out,
                   uint32_t dim,
                   float eps) {
    const uint32_t row = blockIdx.x;
    const float* x_row = x + static_cast<size_t>(row) * dim;
    float* out_row = out + static_cast<size_t>(row) * dim;

    const bool use_vec4 =
        ((dim & 3u) == 0u) && is_16b_aligned(x_row) && is_16b_aligned(out_row) &&
        (weight == nullptr || is_16b_aligned(weight));

    float sum_sq = 0.0f;
    if (use_vec4) {
        const uint32_t dim4 = dim >> 2;
        const float4* x4 = reinterpret_cast<const float4*>(x_row);
        for (uint32_t i = threadIdx.x; i < dim4; i += blockDim.x) {
            const float4 v = x4[i];
            sum_sq = fmaf(v.x, v.x, fmaf(v.y, v.y, fmaf(v.z, v.z, fmaf(v.w, v.w, sum_sq))));
        }
    } else {
        for (uint32_t i = threadIdx.x; i < dim; i += blockDim.x) {
            const float v = x_row[i];
            sum_sq = fmaf(v, v, sum_sq);
        }
    }

    __shared__ float smem[kCoreBlockThreads / kWarpSize];
    const uint32_t warp_id = threadIdx.x / kWarpSize;
    const uint32_t lane = threadIdx.x & (kWarpSize - 1u);

    const float wsum = warp_sum(sum_sq);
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
    if (use_vec4) {
        const uint32_t dim4 = dim >> 2;
        const float4* x4 = reinterpret_cast<const float4*>(x_row);
        const float4* w4 = reinterpret_cast<const float4*>(weight);
        float4* o4 = reinterpret_cast<float4*>(out_row);
        for (uint32_t i = threadIdx.x; i < dim4; i += blockDim.x) {
            const float4 v = x4[i];
            if (w4 != nullptr) {
                const float4 w = __ldg(w4 + i);
                o4[i] = make_float4(v.x * inv_rms * w.x,
                                    v.y * inv_rms * w.y,
                                    v.z * inv_rms * w.z,
                                    v.w * inv_rms * w.w);
            } else {
                o4[i] = make_float4(v.x * inv_rms, v.y * inv_rms, v.z * inv_rms, v.w * inv_rms);
            }
        }
    } else {
        for (uint32_t i = threadIdx.x; i < dim; i += blockDim.x) {
            const float w = (weight != nullptr) ? __ldg(weight + i) : 1.0f;
            out_row[i] = x_row[i] * inv_rms * w;
        }
    }
}

__global__ void __launch_bounds__(kCoreBlockThreads, kCoreMinBlocksPerSm)
swiglu_f32_vec4_kernel(const float* __restrict__ gate,
                       const float* __restrict__ up,
                       float* __restrict__ out,
                       uint32_t n) {
    const uint32_t vec_idx = blockIdx.x * blockDim.x + threadIdx.x;
    const uint32_t n4 = n >> 2;
    if (vec_idx < n4) {
        const float4 g = reinterpret_cast<const float4*>(gate)[vec_idx];
        const float4 u = reinterpret_cast<const float4*>(up)[vec_idx];
        reinterpret_cast<float4*>(out)[vec_idx] = make_float4(
            silu_mul(g.x, u.x),
            silu_mul(g.y, u.y),
            silu_mul(g.z, u.z),
            silu_mul(g.w, u.w));
    } else if (vec_idx == n4) {
        for (uint32_t i = n4 << 2; i < n; ++i) {
            out[i] = silu_mul(gate[i], up[i]);
        }
    }
}

__global__ void __launch_bounds__(kCoreBlockThreads, kCoreMinBlocksPerSm)
swiglu_f32_scalar_kernel(const float* __restrict__ gate,
                         const float* __restrict__ up,
                         float* __restrict__ out,
                         uint32_t n) {
    const uint32_t idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        out[idx] = silu_mul(gate[idx], up[idx]);
    }
}

__global__ void __launch_bounds__(kCoreBlockThreads, kCoreMinBlocksPerSm)
rope_f32_kernel(float* __restrict__ qk,
                uint32_t num_heads,
                uint32_t head_dim,
                float pos_f,
                float neg2_log2_theta_over_dim) {
    const uint32_t half_dim = head_dim >> 1;
    const uint32_t pair_idx = blockIdx.x * blockDim.x + threadIdx.x;
    const uint32_t total_pairs = num_heads * half_dim;
    if (pair_idx >= total_pairs) {
        return;
    }

    const uint32_t head = pair_idx / half_dim;
    const uint32_t d = pair_idx - head * half_dim;

    // theta^(-2d/dim) = 2^(d * (-2 * log2(theta) / dim)) via single-cycle SFU exp2f.
    const float freq = exp2f(static_cast<float>(d) * neg2_log2_theta_over_dim);
    const float angle = pos_f * freq;
    float s = 0.0f;
    float c = 0.0f;
    sincosf(angle, &s, &c);

    float* head_ptr = qk + static_cast<size_t>(head) * head_dim;
    const float x0 = head_ptr[d];
    const float x1 = head_ptr[d + half_dim];
    head_ptr[d] = fmaf(x0, c, -x1 * s);
    head_ptr[d + half_dim] = fmaf(x0, s, x1 * c);
}

}  // namespace

cudaError_t launch_rmsnorm_f32(const float* d_x,
                               const float* d_weight,
                               float* d_out,
                               uint32_t rows,
                               uint32_t dim,
                               float eps,
                               cudaStream_t stream) {
    if (!d_x || !d_out || rows == 0 || dim == 0 || eps < 0.0f || !std::isfinite(eps)) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.rmsnorm_f32");
    rmsnorm_f32_kernel<<<rows, kCoreBlockThreads, 0, stream>>>(d_x, d_weight, d_out, dim, eps);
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
    if (n >= 4u && is_16b_aligned(d_gate) && is_16b_aligned(d_up) && is_16b_aligned(d_out)) {
        const uint32_t n4 = n >> 2;
        const uint32_t total_threads = n4 + ((n & 3u) != 0u ? 1u : 0u);
        const uint32_t blocks = (total_threads + kCoreBlockThreads - 1u) / kCoreBlockThreads;
        swiglu_f32_vec4_kernel<<<blocks, kCoreBlockThreads, 0, stream>>>(d_gate, d_up, d_out, n);
    } else {
        const uint32_t blocks = (n + kCoreBlockThreads - 1u) / kCoreBlockThreads;
        swiglu_f32_scalar_kernel<<<blocks, kCoreBlockThreads, 0, stream>>>(d_gate, d_up, d_out, n);
    }
    return cudaGetLastError();
}

cudaError_t launch_rope_f32(float* d_qk,
                            uint32_t num_heads,
                            uint32_t head_dim,
                            uint32_t pos,
                            float theta_base,
                            cudaStream_t stream) {
    if (!d_qk || num_heads == 0 || head_dim == 0 || (head_dim & 1u) != 0u ||
        !(theta_base > 0.0f) || !std::isfinite(theta_base)) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.rope_f32");
    const uint32_t total_pairs = num_heads * (head_dim >> 1);
    const uint32_t blocks = (total_pairs + kCoreBlockThreads - 1u) / kCoreBlockThreads;
    const float neg2_log2_theta_over_dim =
        static_cast<float>((-2.0 * std::log2(static_cast<double>(theta_base))) /
                           static_cast<double>(head_dim));
    rope_f32_kernel<<<blocks, kCoreBlockThreads, 0, stream>>>(
        d_qk, num_heads, head_dim, static_cast<float>(pos), neg2_log2_theta_over_dim);
    return cudaGetLastError();
}

}  // namespace symon::cuda
