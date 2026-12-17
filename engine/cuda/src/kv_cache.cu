#include "symon_cuda/kv_cache.hpp"
#include "symon_cuda/nvtx_scope.hpp"

#include <cfloat>
#include <cmath>
#include <cstdint>

namespace symon::cuda {

namespace {

constexpr uint32_t kWarpSize = 32u;
constexpr uint32_t kAttnWarps = 4u;
constexpr uint32_t kAttnThreads = kAttnWarps * kWarpSize;
constexpr uint32_t kAppendThreads = 256u;
constexpr uint32_t kMaxVecPerLane = kMaxSupportedHeadDim / kWarpSize;  // 8 floats/lane
constexpr uint32_t kMaxVec4PerLane = kMaxSupportedHeadDim / (kWarpSize * 4u);  // 2 float4/lane

__host__ __device__ __forceinline__ bool is_16b_aligned(const void* ptr) {
    return (reinterpret_cast<uintptr_t>(ptr) & 15u) == 0u;
}

__device__ __forceinline__ float warp_sum(float v) {
    for (int offset = 16; offset > 0; offset >>= 1) {
        v += __shfl_down_sync(0xFFFFFFFFu, v, offset);
    }
    return v;
}

__device__ __forceinline__ float4 ld_kv_stream_f32x4(const float4* ptr) {
    float4 v;
#if defined(__CUDA_ARCH__) && (__CUDA_ARCH__ >= 1000)
    asm volatile(
        "ld.global.nc.L1::evict_first.L2::256B.v4.f32 {%0, %1, %2, %3}, [%4];"
        : "=f"(v.x), "=f"(v.y), "=f"(v.z), "=f"(v.w)
        : "l"(ptr));
#else
    v = __ldg(ptr);
#endif
    return v;
}

__global__ void __launch_bounds__(kAppendThreads, 6)
kv_cache_append_f32_vec4_kernel(float4* __restrict__ k_dst,
                                float4* __restrict__ v_dst,
                                const float4* __restrict__ k_src,
                                const float4* __restrict__ v_src,
                                uint32_t n_vec4) {
    const uint32_t idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n_vec4) {
        k_dst[idx] = __ldg(k_src + idx);
        v_dst[idx] = __ldg(v_src + idx);
    }
}

__global__ void __launch_bounds__(kAppendThreads, 6)
kv_cache_append_f32_scalar_kernel(float* __restrict__ k_dst,
                                  float* __restrict__ v_dst,
                                  const float* __restrict__ k_src,
                                  const float* __restrict__ v_src,
                                  uint32_t n_elems) {
    const uint32_t idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n_elems) {
        k_dst[idx] = __ldg(k_src + idx);
        v_dst[idx] = __ldg(v_src + idx);
    }
}

// Fast 128-bit coalesced float4 path for standard LLM head dimensions (head_dim == 128 or 256).
// Each warp loads 512 contiguous bytes per float4 instruction across all 32 lanes.
__global__ void __launch_bounds__(kAttnThreads, 8)
gqa_decode_attention_f32_vec4_kernel(const float* __restrict__ q_all,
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
    const uint32_t head_dim4 = head_dim >> 2;
    const uint32_t vec4_iters = head_dim4 / kWarpSize;  // 1 for d=128, 2 for d=256
    const size_t token_stride4 = static_cast<size_t>(num_kv_heads) * static_cast<size_t>(head_dim4);
    const size_t kv_head_off4 = static_cast<size_t>(kv_head) * static_cast<size_t>(head_dim4);

    const float4* q4_ptr = reinterpret_cast<const float4*>(q_all) + static_cast<size_t>(q_head) * head_dim4;
    const float4* k4_layer = reinterpret_cast<const float4*>(k_layer);
    const float4* v4_layer = reinterpret_cast<const float4*>(v_layer);

    float4 q_reg[kMaxVec4PerLane];
    float4 o_reg[kMaxVec4PerLane];
    #pragma unroll
    for (uint32_t i = 0; i < kMaxVec4PerLane; ++i) {
        if (i < vec4_iters) {
            q_reg[i] = __ldg(q4_ptr + lane + i * kWarpSize);
            o_reg[i] = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
        }
    }

    float m_w = -FLT_MAX;
    float l_w = 0.0f;

    for (uint32_t t = warp_id; t < seq_len; t += kAttnWarps) {
        const size_t base4 = static_cast<size_t>(t) * token_stride4 + kv_head_off4;
        const float4* k_ptr = k4_layer + base4;
        const float4* v_ptr = v4_layer + base4;

        float dot = 0.0f;
        #pragma unroll
        for (uint32_t i = 0; i < kMaxVec4PerLane; ++i) {
            if (i < vec4_iters) {
                const float4 kv = ld_kv_stream_f32x4(k_ptr + lane + i * kWarpSize);
                dot = fmaf(q_reg[i].x, kv.x,
                      fmaf(q_reg[i].y, kv.y,
                      fmaf(q_reg[i].z, kv.z,
                      fmaf(q_reg[i].w, kv.w, dot))));
            }
        }
        dot = warp_sum(dot);
        const float score = __shfl_sync(0xFFFFFFFFu, dot, 0) * scale;

        const float m_new = fmaxf(m_w, score);
        const float alpha = (l_w > 0.0f) ? expf(m_w - m_new) : 0.0f;
        const float p = expf(score - m_new);
        l_w = fmaf(l_w, alpha, p);
        #pragma unroll
        for (uint32_t i = 0; i < kMaxVec4PerLane; ++i) {
            if (i < vec4_iters) {
                const float4 vv = ld_kv_stream_f32x4(v_ptr + lane + i * kWarpSize);
                o_reg[i].x = fmaf(o_reg[i].x, alpha, p * vv.x);
                o_reg[i].y = fmaf(o_reg[i].y, alpha, p * vv.y);
                o_reg[i].z = fmaf(o_reg[i].z, alpha, p * vv.z);
                o_reg[i].w = fmaf(o_reg[i].w, alpha, p * vv.w);
            }
        }
        m_w = m_new;
    }

    __shared__ float sm_m[kAttnWarps];
    __shared__ float sm_l[kAttnWarps];
    __shared__ float4 sm_o[kAttnWarps * (kMaxSupportedHeadDim / 4u)];

    if (lane == 0u) {
        sm_m[warp_id] = m_w;
        sm_l[warp_id] = l_w;
    }
    for (uint32_t i = 0; i < vec4_iters; ++i) {
        sm_o[warp_id * head_dim4 + lane + i * kWarpSize] = o_reg[i];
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
                l_total = fmaf(sm_l[w], w_scale[w], l_total);
            } else {
                w_scale[w] = 0.0f;
            }
        }
        const float inv_l = (l_total > 0.0f) ? (1.0f / l_total) : 0.0f;
        float4* out4_ptr = reinterpret_cast<float4*>(out_all) + static_cast<size_t>(q_head) * head_dim4;
        for (uint32_t i = 0; i < vec4_iters; ++i) {
            const uint32_t d4 = lane + i * kWarpSize;
            float4 acc = make_float4(0.0f, 0.0f, 0.0f, 0.0f);
            for (uint32_t w = 0; w < kAttnWarps; ++w) {
                const float4 ov = sm_o[w * head_dim4 + d4];
                const float ws = w_scale[w];
                acc.x = fmaf(ov.x, ws, acc.x);
                acc.y = fmaf(ov.y, ws, acc.y);
                acc.z = fmaf(ov.z, ws, acc.z);
                acc.w = fmaf(ov.w, ws, acc.w);
            }
            out4_ptr[d4] = make_float4(acc.x * inv_l, acc.y * inv_l, acc.z * inv_l, acc.w * inv_l);
        }
    }
}

// Generic path for all remaining valid head_dims (32, 64, 96, 160, 192, 224) or unaligned pointers.
__global__ void __launch_bounds__(kAttnThreads, 8)
gqa_decode_attention_f32_kernel(const float* __restrict__ q_all,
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
        q_reg[i] = __ldg(q_ptr + lane + i * kWarpSize);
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
            dot = fmaf(q_reg[i], __ldg(k_ptr + lane + i * kWarpSize), dot);
        }
        dot = warp_sum(dot);
        const float score = __shfl_sync(0xFFFFFFFFu, dot, 0) * scale;

        const float m_new = fmaxf(m_w, score);
        const float alpha = (l_w > 0.0f) ? expf(m_w - m_new) : 0.0f;
        const float p = expf(score - m_new);
        l_w = fmaf(l_w, alpha, p);
        for (uint32_t i = 0; i < vec_iters; ++i) {
            o_reg[i] = fmaf(o_reg[i], alpha, p * __ldg(v_ptr + lane + i * kWarpSize));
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
                l_total = fmaf(sm_l[w], w_scale[w], l_total);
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
    float* k_dst = cache.d_k + offset;
    float* v_dst = cache.d_v + offset;

    if ((n_elems & 3u) == 0u && is_16b_aligned(k_dst) && is_16b_aligned(v_dst) &&
        is_16b_aligned(d_k_new) && is_16b_aligned(d_v_new)) {
        const uint32_t n_vec4 = n_elems >> 2;
        const uint32_t blocks = (n_vec4 + kAppendThreads - 1u) / kAppendThreads;
        kv_cache_append_f32_vec4_kernel<<<blocks, kAppendThreads, 0, stream>>>(
            reinterpret_cast<float4*>(k_dst),
            reinterpret_cast<float4*>(v_dst),
            reinterpret_cast<const float4*>(d_k_new),
            reinterpret_cast<const float4*>(d_v_new),
            n_vec4);
    } else {
        const uint32_t blocks = (n_elems + kAppendThreads - 1u) / kAppendThreads;
        kv_cache_append_f32_scalar_kernel<<<blocks, kAppendThreads, 0, stream>>>(
            k_dst, v_dst, d_k_new, d_v_new, n_elems);
    }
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
    const dim3 block(kAttnThreads);
    const float* k_layer = cache.d_k + layer_off;
    const float* v_layer = cache.d_v + layer_off;

    if ((cache.spec.head_dim % (kWarpSize * 4u)) == 0u &&
        is_16b_aligned(d_q) && is_16b_aligned(k_layer) &&
        is_16b_aligned(v_layer) && is_16b_aligned(d_out)) {
        gqa_decode_attention_f32_vec4_kernel<<<grid, block, 0, stream>>>(
            d_q,
            k_layer,
            v_layer,
            d_out,
            seq_len,
            num_q_heads,
            cache.spec.num_kv_heads,
            cache.spec.head_dim,
            scale);
    } else {
        gqa_decode_attention_f32_kernel<<<grid, block, 0, stream>>>(
            d_q,
            k_layer,
            v_layer,
            d_out,
            seq_len,
            num_q_heads,
            cache.spec.num_kv_heads,
            cache.spec.head_dim,
            scale);
    }
    return cudaGetLastError();
}

}  // namespace symon::cuda
