#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <unordered_map>

#include <cuda_runtime.h>

#include "symon_cuda/format.hpp"

namespace symon::cuda {

// Locked RTX 5070 Ti (15.92 GiB = 16,303 MiB) 4-partition VRAM budget ledger.
enum class PartitionId : uint32_t {
    Encoder = 0,          // 1.50 GiB
    LlmDecoder = 1,       // 7.50 GiB
    DiffusersDecoder = 2, // 3.50 GiB
    Auxiliary = 3,        // 3.42 GiB
};

constexpr size_t kMiB = 1024ull * 1024ull;
constexpr size_t default_partition_budget_bytes(PartitionId id) {
    switch (id) {
        case PartitionId::Encoder:
            return 1536ull * kMiB;  // 1.50 GiB
        case PartitionId::LlmDecoder:
            return 7680ull * kMiB;  // 7.50 GiB
        case PartitionId::DiffusersDecoder:
            return 3584ull * kMiB;  // 3.50 GiB
        case PartitionId::Auxiliary:
            return 3503ull * kMiB;  // 3.42 GiB (1536+7680+3584+3503 = 16303 MiB)
    }
    return 0;
}

const char* partition_name(PartitionId id);

struct VramUsageSnapshot {
    size_t budget_bytes = 0;
    size_t used_bytes = 0;
    size_t peak_bytes = 0;
    size_t device_free_bytes = 0;
    size_t device_total_bytes = 0;
};

// Hard-capped 128-byte aligned VRAM partition allocator backed by a dedicated CUDA mempool.
// Refuses allocations that exceed the partition budget or live free VRAM rather than spilling to host RAM.
class VramPartitionArena {
public:
    explicit VramPartitionArena(PartitionId id,
                                size_t budget_bytes = 0,
                                size_t device_headroom_bytes = 64ull * kMiB);
    ~VramPartitionArena();

    VramPartitionArena(const VramPartitionArena&) = delete;
    VramPartitionArena& operator=(const VramPartitionArena&) = delete;

    PartitionId id() const { return id_; }
    size_t budget_bytes() const { return budget_bytes_; }
    size_t used_bytes() const { return used_bytes_; }
    size_t peak_bytes() const { return peak_bytes_; }
    size_t remaining_bytes() const {
        return (used_bytes_ <= budget_bytes_) ? (budget_bytes_ - used_bytes_) : 0;
    }

    void* allocate(size_t bytes, cudaStream_t stream = nullptr);
    void deallocate(void* ptr, cudaStream_t stream = nullptr);
    void release_all(cudaStream_t stream = nullptr);
    VramUsageSnapshot snapshot() const;

private:
    PartitionId id_;
    size_t budget_bytes_;
    size_t device_headroom_bytes_;
    size_t used_bytes_ = 0;
    size_t peak_bytes_ = 0;
    cudaMemPool_t pool_ = nullptr;
    std::unordered_map<void*, size_t> allocations_;
};

// Device-resident Symon MXFP8 weight matrix with separate 128-byte aligned weights[] + scales[].
struct DeviceMXFP8Matrix {
    MatrixSpec spec;
    uint8_t* d_weights = nullptr;
    uint8_t* d_scales = nullptr;

    bool valid() const { return d_weights != nullptr && d_scales != nullptr; }
    size_t total_vram_bytes() const {
        return spec.aligned_weights_bytes() + spec.aligned_scales_bytes();
    }
};

cudaError_t allocate_device_mxfp8(VramPartitionArena& arena, const MatrixSpec& spec,
                                  DeviceMXFP8Matrix* out, cudaStream_t stream = nullptr);

void free_device_mxfp8(VramPartitionArena& arena, DeviceMXFP8Matrix* mat,
                       cudaStream_t stream = nullptr);

cudaError_t upload_mxfp8_matrix(const HostMXFP8Matrix& host, DeviceMXFP8Matrix& dev,
                                cudaStream_t stream = nullptr);

cudaError_t download_mxfp8_matrix(const DeviceMXFP8Matrix& dev, HostMXFP8Matrix* host,
                                  cudaStream_t stream = nullptr);

// High-throughput double-buffered pinned-host streaming loader (CUDA Best Practices Guide §10.1.1-10.1.2).
// Streams a checked-out local NVMe SM8M file directly into a VramPartitionArena using bounded 2 x 4 MiB
// page-locked staging buffers, overlapping disk reads, Slice-by-4 CRC32 verification, and async PCIe H2D DMA.
// On CRC32 mismatch or I/O error, automatically frees VRAM so corrupt weights never remain resident.
cudaError_t load_mxfp8_file_to_device(const std::string& path,
                                      VramPartitionArena& arena,
                                      DeviceMXFP8Matrix* out,
                                      cudaStream_t stream = nullptr,
                                      std::string* error_out = nullptr);

// Blackwell L2 cache persistence control (CUDA Programming Guide §4.15).
// Pins small, repeatedly read activations/KV metadata in L2 while streaming large weight matrices.
struct L2PersistenceCaps {
    size_t l2_cache_bytes = 0;
    size_t max_persisting_bytes = 0;
    size_t max_window_bytes = 0;
};

L2PersistenceCaps query_l2_persistence_caps(int device = -1);

// Sets the device-wide persisting L2 set-aside limit (clamped to hardware max).
cudaError_t configure_l2_persisting_size(size_t bytes);

// Configures a persisting L2 access policy window on `stream` for [ptr, ptr + bytes).
// Safe no-op (returns cudaSuccess) on GPUs that do not support persisting L2 windows.
cudaError_t pin_l2_persisting_window(cudaStream_t stream, void* ptr, size_t bytes,
                                     float hit_ratio = 1.0f);

// Applies a persisting L2 access policy window directly to every kernel node in a captured CUDA Graph
// (CUDA Programming Guide §4.15.2: cudaGraphKernelNodeSetAttribute).
cudaError_t pin_graph_l2_persisting_window(cudaGraph_t graph, void* ptr, size_t bytes,
                                           float hit_ratio = 1.0f);

// Clears the stream's L2 access policy window and resets persisting L2 cache lines.
cudaError_t reset_l2_persisting_window(cudaStream_t stream);

}  // namespace symon::cuda
