#pragma once

#include <cstddef>
#include <cstdint>

#include <cuda_runtime.h>

#include "symon_cuda/format.hpp"
#include "symon_cuda/vram_arena.hpp"

namespace symon::cuda {

constexpr uint32_t kMaxSupportedHeadDim = 256u;

// Contiguous [num_layers, max_seq_len, num_kv_heads, head_dim] FP32 KV cache layout.
struct KvCacheSpec {
    uint32_t num_layers = 0;
    uint32_t max_seq_len = 0;
    uint32_t num_kv_heads = 0;
    uint32_t head_dim = 0;

    bool valid() const {
        return num_layers > 0 && max_seq_len > 0 && num_kv_heads > 0 &&
               head_dim > 0 && head_dim <= kMaxSupportedHeadDim && (head_dim % 32u) == 0u;
    }

    size_t token_stride_elems() const {
        return static_cast<size_t>(num_kv_heads) * static_cast<size_t>(head_dim);
    }

    size_t layer_stride_elems() const {
        return static_cast<size_t>(max_seq_len) * token_stride_elems();
    }

    size_t total_elems() const {
        return static_cast<size_t>(num_layers) * layer_stride_elems();
    }

    size_t plane_bytes() const { return total_elems() * sizeof(float); }
    size_t aligned_plane_bytes() const { return align_up(plane_bytes(), kVramAlignBytes); }
    size_t total_vram_bytes() const { return 2u * aligned_plane_bytes(); }
};

struct DeviceKvCache {
    KvCacheSpec spec;
    float* d_k = nullptr;
    float* d_v = nullptr;

    bool valid() const { return spec.valid() && d_k != nullptr && d_v != nullptr; }
    size_t total_vram_bytes() const { return spec.total_vram_bytes(); }
};

cudaError_t allocate_device_kv_cache(VramPartitionArena& arena, const KvCacheSpec& spec,
                                     DeviceKvCache* out, cudaStream_t stream = nullptr);

void free_device_kv_cache(VramPartitionArena& arena, DeviceKvCache* cache,
                          cudaStream_t stream = nullptr);

// O(1) append of one token's [num_kv_heads, head_dim] K and V vectors into (layer_idx, pos).
cudaError_t launch_kv_cache_append_f32(const DeviceKvCache& cache,
                                       uint32_t layer_idx,
                                       uint32_t pos,
                                       const float* d_k_new,
                                       const float* d_v_new,
                                       cudaStream_t stream = nullptr);

// Single-token Grouped-Query Attention (GQA) decode with streaming online softmax across 0..seq_len-1.
// Zero O(seq_len) shared-memory limit; 100% CUDA Graph capturable.
// Inputs:  d_q   [num_q_heads, head_dim], cache [num_layers, max_seq_len, num_kv_heads, head_dim]
// Outputs: d_out [num_q_heads, head_dim]
cudaError_t launch_gqa_decode_attention_f32(const float* d_q,
                                            const DeviceKvCache& cache,
                                            uint32_t layer_idx,
                                            uint32_t seq_len,
                                            uint32_t num_q_heads,
                                            float* d_out,
                                            cudaStream_t stream = nullptr);

}  // namespace symon::cuda
