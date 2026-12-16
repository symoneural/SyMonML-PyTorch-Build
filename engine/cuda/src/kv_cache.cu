#include "symon_cuda/kv_cache.hpp"
#include "symon_cuda/nvtx_scope.hpp"

#include <cmath>
#include <cfloat>

namespace symon::cuda {

namespace {

constexpr uint32_t kWarpSize = 32u;
constexpr uint32_t kAttnWarps = 4u;
constexpr uint32_t kMaxVecPerLane = kMaxSupportedHeadDim / kWarpSize;  // 8 floats/lane

__device__ __forceinline__ float warp_sum(float v) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        v += __shfl_down_sync(0xFFFFFFFFu, v, offset);
    }
    return v;
}

__global__ void kv_cache_append_f32_kernel(float* __restrict__ k_dst,
                                           float* __restrict__ v_dst,
                                           const float* __restrict__ k_src,
                                           const float* __restrict__ v_src,
                                           uint32_t n_elems) {
    const uint32_t idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n_elems) {
        k_dst[idx] = k_src[idx];
        v_dst[idx] = v_src[idx];
    }
}

// One block (4 warps = 128 threads) computes one query head across [0 .. seq_len - 1].
// Each warp streams a strided subset of KV positions using online softmax in registers,
// then all 4 warps merge exactly via tiny fixed shared memory (independent of seq_len).
__global__ void gqa_decode_attention_f32_kernel(const float* __restrict__ q_all,
                                                const float* __restrict__ k_layer,
                                                const float* __restrict__ v_layer,
                                                float* __restrict__ out_all,
                                                uint32_t seq_len,
                                                uint32_t num_q_heads,
                                                uint32_t num_kv_heads,
                                                uint32_t head_dim,
                                                float scale) {
    const uint32_t q_head = blockIdx.x;
    if (q_head >= num_q_heads) {
        return;
    }

    const uint32_t group_size = num_q_heads / num_kv_heads;
    const uint32_t kv_head = q_head / group_size;
    const uint32_t warp_id = threadIdx.x / kWarpSize;
    const uint32_t lane = threadIdx.x & (kWarpSize - 1u);
    const uint32_t vec_iters = head_dim / kWarpSize;  // <= kMaxVecPerLane
    const size_t token_stride = static_cast<size_t>(num_kv_heads) * static_cast<size_t>(head_dim);
    const size_t kv_head_off = static_cast<size_t>(kv_head) * static_cast<size_t>(head_dim);

    const float* q_ptr = q_all + static_cast<size_t>(q_head) * head_dim;

    // Load Q into per-lane registers once.
    float q_reg[kMaxVecPerLane];
    float o_reg[kMaxVecPerLane];
    for (uint32_t i = 0; i < vec_iters; ++i) {
        q_reg[i] = q_ptr[lane + i * kWarpSize];
        o_reg[i] = 0.0f;
    }

    float m_w = -FLT_MAX;
    float l_w = 0.0f;

    for (uint32_t t = warp_id; t < seq_len; t += kAttnWarps) {
        const size_t base = static_cast<size_t>(t) * token_stride + kv_head_off;
        const float* k_ptr = k_layer + base;
        const float* v_ptr = v_layer + base;

        float dot = 0.0f;
        for (uint32_t i = 0; i < vec_iters; ++i) {
            dot = fmaf(q_reg[i], k_ptr[lane + i * kWarpSize], dot);
        }
        dot = warp_sum(dot);
        const float score = __shfl_sync(0xFFFFFFFFu, dot, 0) * scale;

        const float m_new = fmaxf(m_w, score);
        const float alpha = (l_w > 0.0f) ? expf(m_w - m_new) : 0.0f;
        const float p = expf(score - m_new);
        l_w = l_w * alpha + p;
        for (uint32_t i = 0; i < vec_iters; ++i) {
            o_reg[i] = o_reg[i] * alpha + p * v_ptr[lane + i * kWarpSize];
        }
        m_w = m_new;
    }

    // Merge across the 4 warps in fixed shared memory.
    __shared__ float sm_m[kAttnWarps];
    __shared__ float sm_l[kAttnWarps];
    __shared__ float sm_o[kAttnWarps * kMaxSupportedHeadDim];

    if (lane == 0u) {
        sm_m[warp_id] = m_w;
        sm_l[warp_id] = l_w;
    }
    for (uint32_t i = 0; i < vec_iters; ++i) {
        sm_o[warp_id * head_dim + lane + i * kWarpSize] = o_reg[i];
    }
    __syncthreads();

    if (warp_id == 0u) {
        float m_global = -FLT_MAX;
        for (uint32_t w = 0; w < kAttnWarps; ++w) {
            if (sm_l[w] > 0.0f) {
                m_global = fmaxf(m_global, sm_m[w]);
            }
        }
        float w_scale[kAttnWarps];
        float l_total = 0.0f;
        for (uint32_t w = 0; w < kAttnWarps; ++w) {
            if (sm_l[w] > 0.0f) {
                w_scale[w] = expf(sm_m[w] - m_global);
                l_total += sm_l[w] * w_scale[w];
            } else {
                w_scale[w] = 0.0f;
            }
        }
        const float inv_l = (l_total > 0.0f) ? (1.0f / l_total) : 0.0f;
        float* out_ptr = out_all + static_cast<size_t>(q_head) * head_dim;
        for (uint32_t i = 0; i < vec_iters; ++i) {
            const uint32_t d = lane + i * kWarpSize;
            float acc = 0.0f;
            for (uint32_t w = 0; w < kAttnWarps; ++w) {
                acc = fmaf(sm_o[w * head_dim + d], w_scale[w], acc);
            }
            out_ptr[d] = acc * inv_l;
        }
    }
}

}  // namespace

cudaError_t allocate_device_kv_cache(VramPartitionArena& arena, const KvCacheSpec& spec,
                                     DeviceKvCache* out, cudaStream_t stream) {
    if (out == nullptr || !spec.valid()) {
        return cudaErrorInvalidValue;
    }
    const size_t plane = spec.aligned_plane_bytes();
    if (2u * plane > arena.remaining_bytes()) {
        return cudaErrorMemoryAllocation;
    }
    void* dk = arena.allocate(plane, stream);
    if (dk == nullptr) {
        return cudaErrorMemoryAllocation;
    }
    void* dv = arena.allocate(plane, stream);
    if (dv == nullptr) {
        arena.deallocate(dk, stream);
        return cudaErrorMemoryAllocation;
    }
    out->spec = spec;
    out->d_k = static_cast<float*>(dk);
    out->d_v = static_cast<float*>(dv);
    return cudaSuccess;
}

void free_device_kv_cache(VramPartitionArena& arena, DeviceKvCache* cache,
                          cudaStream_t stream) {
    if (cache == nullptr) {
        return;
    }
    arena.deallocate(cache->d_k, stream);
    arena.deallocate(cache->d_v, stream);
    cache->d_k = nullptr;
    cache->d_v = nullptr;
}

cudaError_t launch_kv_cache_append_f32(const DeviceKvCache& cache,
                                       uint32_t layer_idx,
                                       uint32_t pos,
                                       const float* d_k_new,
                                       const float* d_v_new,
                                       cudaStream_t stream) {
    if (!cache.valid() || !d_k_new || !d_v_new ||
        layer_idx >= cache.spec.num_layers || pos >= cache.spec.max_seq_len) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.kv_cache_append_f32");
    const size_t offset = static_cast<size_t>(layer_idx) * cache.spec.layer_stride_elems() +
                          static_cast<size_t>(pos) * cache.spec.token_stride_elems();
    const uint32_t n_elems = static_cast<uint32_t>(cache.spec.token_stride_elems());
    constexpr uint32_t kThreads = 256u;
    const uint32_t blocks = (n_elems + kThreads - 1u) / kThreads;
    kv_cache_append_f32_kernel<<<blocks, kThreads, 0, stream>>>(
        cache.d_k + offset, cache.d_v + offset, d_k_new, d_v_new, n_elems);
    return cudaGetLastError();
}

cudaError_t launch_gqa_decode_attention_f32(const float* d_q,
                                            const DeviceKvCache& cache,
                                            uint32_t layer_idx,
                                            uint32_t seq_len,
                                            uint32_t num_q_heads,
                                            float* d_out,
                                            cudaStream_t stream) {
    if (!d_q || !d_out || !cache.valid() ||
        layer_idx >= cache.spec.num_layers || seq_len == 0 || seq_len > cache.spec.max_seq_len ||
        num_q_heads == 0 || (num_q_heads % cache.spec.num_kv_heads) != 0u) {
        return cudaErrorInvalidValue;
    }
    NvtxScope scope("symon.cuda.gqa_decode_attention_f32");
    const size_t layer_off = static_cast<size_t>(layer_idx) * cache.spec.layer_stride_elems();
    const float scale = 1.0f / std::sqrt(static_cast<float>(cache.spec.head_dim));
    const dim3 grid(num_q_heads);
    const dim3 block(kAttnWarps * kWarpSize);
    gqa_decode_attention_f32_kernel<<<grid, block, 0, stream>>>(
        d_q,
        cache.d_k + layer_off,
        cache.d_v + layer_off,
        d_out,
        seq_len,
        num_q_heads,
        cache.spec.num_kv_heads,
        cache.spec.head_dim,
        scale);
    return cudaGetLastError();
}

}  // namespace symon::cuda
