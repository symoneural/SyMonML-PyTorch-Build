#include "symon_cuda/vram_arena.hpp"

#include <algorithm>
#include <cstdio>
#include <vector>

#if defined(__linux__)
#include <fcntl.h>
#endif

namespace symon::cuda {

const char* partition_name(PartitionId id) {
    switch (id) {
        case PartitionId::Encoder:
            return "Encoder";
        case PartitionId::LlmDecoder:
            return "LLM Decoder";
        case PartitionId::DiffusersDecoder:
            return "Diffusers Decoder";
        case PartitionId::Auxiliary:
            return "Auxiliary Driver";
    }
    return "Unknown";
}

VramPartitionArena::VramPartitionArena(PartitionId id,
                                       size_t budget_bytes,
                                       size_t device_headroom_bytes)
    : id_(id),
      budget_bytes_(budget_bytes > 0 ? budget_bytes : default_partition_budget_bytes(id)),
      device_headroom_bytes_(device_headroom_bytes) {
    int device = 0;
    if (cudaGetDevice(&device) == cudaSuccess) {
        int mempool_supported = 0;
        if (cudaDeviceGetAttribute(&mempool_supported, cudaDevAttrMemoryPoolsSupported, device) == cudaSuccess &&
            mempool_supported != 0) {
            cudaMemPoolProps props{};
            props.allocType = cudaMemAllocationTypePinned;
            props.handleTypes = cudaMemHandleTypeNone;
            props.location.type = cudaMemLocationTypeDevice;
            props.location.id = device;
            if (cudaMemPoolCreate(&pool_, &props) == cudaSuccess) {
                uint64_t threshold = static_cast<uint64_t>(budget_bytes_);
                cudaMemPoolSetAttribute(pool_, cudaMemPoolAttrReleaseThreshold, &threshold);
            } else {
                pool_ = nullptr;
            }
        }
    }
}

VramPartitionArena::~VramPartitionArena() {
    release_all(nullptr);
    if (pool_ != nullptr) {
        cudaMemPoolDestroy(pool_);
        pool_ = nullptr;
    }
}

void* VramPartitionArena::allocate(size_t bytes, cudaStream_t stream) {
    if (bytes == 0) {
        return nullptr;
    }
    const size_t aligned = align_up(bytes, kVramAlignBytes);
    if (aligned > remaining_bytes()) {
        return nullptr;
    }

    size_t free_vram = 0;
    size_t total_vram = 0;
    if (cudaMemGetInfo(&free_vram, &total_vram) == cudaSuccess) {
        if (aligned + device_headroom_bytes_ > free_vram) {
            return nullptr;
        }
    }

    void* ptr = nullptr;
    cudaError_t err = cudaSuccess;
    if (pool_ != nullptr) {
        err = cudaMallocFromPoolAsync(&ptr, aligned, pool_, stream);
    } else {
        err = cudaMalloc(&ptr, aligned);
    }
    if (err != cudaSuccess || ptr == nullptr) {
        return nullptr;
    }

    allocations_[ptr] = aligned;
    used_bytes_ += aligned;
    peak_bytes_ = std::max(peak_bytes_, used_bytes_);
    return ptr;
}

void VramPartitionArena::deallocate(void* ptr, cudaStream_t stream) {
    if (ptr == nullptr) {
        return;
    }
    auto it = allocations_.find(ptr);
    if (it == allocations_.end()) {
        return;
    }
    const size_t sz = it->second;
    allocations_.erase(it);
    used_bytes_ = (used_bytes_ >= sz) ? (used_bytes_ - sz) : 0;
    if (pool_ != nullptr) {
        cudaFreeAsync(ptr, stream);
    } else {
        cudaFree(ptr);
    }
}

void VramPartitionArena::release_all(cudaStream_t stream) {
    for (const auto& kv : allocations_) {
        if (pool_ != nullptr) {
            cudaFreeAsync(kv.first, stream);
        } else {
            cudaFree(kv.first);
        }
    }
    allocations_.clear();
    used_bytes_ = 0;
    if (pool_ != nullptr) {
        cudaStreamSynchronize(stream);
        cudaMemPoolTrimTo(pool_, 0);
    }
}

VramUsageSnapshot VramPartitionArena::snapshot() const {
    VramUsageSnapshot snap;
    snap.budget_bytes = budget_bytes_;
    snap.used_bytes = used_bytes_;
    snap.peak_bytes = peak_bytes_;
    cudaMemGetInfo(&snap.device_free_bytes, &snap.device_total_bytes);
    return snap;
}

cudaError_t allocate_device_mxfp8(VramPartitionArena& arena, const MatrixSpec& spec,
                                  DeviceMXFP8Matrix* out, cudaStream_t stream) {
    if (out == nullptr || spec.rows == 0 || spec.cols == 0) {
        return cudaErrorInvalidValue;
    }
    const size_t w_bytes = spec.aligned_weights_bytes();
    const size_t s_bytes = spec.aligned_scales_bytes();
    if (w_bytes + s_bytes > arena.remaining_bytes()) {
        return cudaErrorMemoryAllocation;
    }

    void* d_w = arena.allocate(w_bytes, stream);
    if (d_w == nullptr) {
        return cudaErrorMemoryAllocation;
    }
    void* d_s = arena.allocate(s_bytes, stream);
    if (d_s == nullptr) {
        arena.deallocate(d_w, stream);
        return cudaErrorMemoryAllocation;
    }

    out->spec = spec;
    out->d_weights = static_cast<uint8_t*>(d_w);
    out->d_scales = static_cast<uint8_t*>(d_s);
    return cudaSuccess;
}

void free_device_mxfp8(VramPartitionArena& arena, DeviceMXFP8Matrix* mat,
                       cudaStream_t stream) {
    if (mat == nullptr) {
        return;
    }
    arena.deallocate(mat->d_weights, stream);
    arena.deallocate(mat->d_scales, stream);
    mat->d_weights = nullptr;
    mat->d_scales = nullptr;
}

cudaError_t upload_mxfp8_matrix(const HostMXFP8Matrix& host, DeviceMXFP8Matrix& dev,
                                cudaStream_t stream) {
    if (!dev.valid() || host.weights.size() != dev.spec.weights_bytes() ||
        host.scales.size() != dev.spec.scales_bytes()) {
        return cudaErrorInvalidValue;
    }
    cudaError_t err = cudaMemcpyAsync(dev.d_weights, host.weights.data(), host.weights.size(),
                                      cudaMemcpyHostToDevice, stream);
    if (err != cudaSuccess) {
        return err;
    }
    return cudaMemcpyAsync(dev.d_scales, host.scales.data(), host.scales.size(),
                           cudaMemcpyHostToDevice, stream);
}

cudaError_t download_mxfp8_matrix(const DeviceMXFP8Matrix& dev, HostMXFP8Matrix* host,
                                  cudaStream_t stream) {
    if (!dev.valid() || host == nullptr) {
        return cudaErrorInvalidValue;
    }
    host->spec = dev.spec;
    host->weights.resize(dev.spec.weights_bytes());
    host->scales.resize(dev.spec.scales_bytes());
    cudaError_t err = cudaMemcpyAsync(host->weights.data(), dev.d_weights, host->weights.size(),
                                      cudaMemcpyDeviceToHost, stream);
    if (err != cudaSuccess) {
        return err;
    }
    err = cudaMemcpyAsync(host->scales.data(), dev.d_scales, host->scales.size(),
                          cudaMemcpyDeviceToHost, stream);
    if (err != cudaSuccess) {
        return err;
    }
    return cudaStreamSynchronize(stream);
}

cudaError_t load_mxfp8_file_to_device(const std::string& path,
                                      VramPartitionArena& arena,
                                      DeviceMXFP8Matrix* out,
                                      cudaStream_t stream,
                                      std::string* error_out) {
    if (out == nullptr || path.empty()) {
        if (error_out) *error_out = "invalid output pointer or empty path";
        return cudaErrorInvalidValue;
    }

    FILE* fp = std::fopen(path.c_str(), "rb");
    if (fp == nullptr) {
        if (error_out) *error_out = "failed to open local SM8M file";
        return cudaErrorFileNotFound;
    }

#if defined(__linux__)
    const int fd = fileno(fp);
    if (fd >= 0) {
        (void)posix_fadvise(fd, 0, 0, POSIX_FADV_SEQUENTIAL | POSIX_FADV_WILLNEED);
    }
#endif

    FileHeader hdr{};
    if (std::fread(&hdr, sizeof(hdr), 1, fp) != 1) {
        std::fclose(fp);
        if (error_out) *error_out = "truncated MXFP8 header";
        return cudaErrorInvalidValue;
    }
    if (hdr.magic != kFormatMagic || hdr.version != kFormatVersion) {
        std::fclose(fp);
        if (error_out) *error_out = "invalid MXFP8 magic or unsupported version";
        return cudaErrorInvalidValue;
    }
    if (hdr.rows == 0 || hdr.cols == 0 || hdr.cols_pad != pad_k(hdr.cols)) {
        std::fclose(fp);
        if (error_out) *error_out = "corrupt matrix dimensions in MXFP8 header";
        return cudaErrorInvalidValue;
    }
    const MatrixSpec spec{hdr.rows, hdr.cols, hdr.cols_pad, hdr.flags};
    if (hdr.weights_bytes != spec.weights_bytes() || hdr.scales_bytes != spec.scales_bytes()) {
        std::fclose(fp);
        if (error_out) *error_out = "header byte lengths do not match dimensions";
        return cudaErrorInvalidValue;
    }
    if ((hdr.weights_offset % kVramAlignBytes) != 0 || (hdr.scales_offset % kVramAlignBytes) != 0) {
        std::fclose(fp);
        if (error_out) *error_out = "unaligned section offsets in MXFP8 file";
        return cudaErrorInvalidValue;
    }

    DeviceMXFP8Matrix dev{};
    cudaError_t err = allocate_device_mxfp8(arena, spec, &dev, stream);
    if (err != cudaSuccess) {
        std::fclose(fp);
        if (error_out) *error_out = "VRAM partition allocation failed";
        return err;
    }

    // Bounded double-buffered pinned host staging (2 x <= 4 MiB) per CUDA Best Practices Guide §10.1.1-10.1.2.
    constexpr size_t kMaxStageBytes = 4ull * kMiB;
    const size_t max_section = std::max<size_t>(static_cast<size_t>(hdr.weights_bytes),
                                                static_cast<size_t>(hdr.scales_bytes));
    const size_t stage_bytes = std::max<size_t>(kVramAlignBytes, std::min<size_t>(kMaxStageBytes, max_section));

    uint8_t* pinned[2] = {nullptr, nullptr};
    cudaEvent_t done[2] = {nullptr, nullptr};
    bool slot_busy[2] = {false, false};

    auto cleanup = [&](bool free_dev) {
        for (int i = 0; i < 2; ++i) {
            if (done[i] != nullptr) {
                if (slot_busy[i]) {
                    cudaEventSynchronize(done[i]);
                }
                cudaEventDestroy(done[i]);
            }
            if (pinned[i] != nullptr) {
                cudaFreeHost(pinned[i]);
            }
        }
        if (free_dev) {
            free_device_mxfp8(arena, &dev, stream);
        }
        std::fclose(fp);
    };

    for (int i = 0; i < 2; ++i) {
        err = cudaHostAlloc(&pinned[i], stage_bytes, cudaHostAllocDefault);
        if (err != cudaSuccess) {
            cleanup(true);
            if (error_out) *error_out = "cudaHostAlloc pinned staging allocation failed";
            return err;
        }
        err = cudaEventCreateWithFlags(&done[i], cudaEventDisableTiming);
        if (err != cudaSuccess) {
            cleanup(true);
            if (error_out) *error_out = "cudaEventCreateWithFlags failed";
            return err;
        }
    }

    uint32_t running_crc = 0xFFFFFFFFu;
    int slot = 0;

    auto stream_section = [&](uint64_t file_offset, size_t total_bytes, uint8_t* dst_dev) -> cudaError_t {
        if (fseeko(fp, static_cast<off_t>(file_offset), SEEK_SET) != 0) {
            if (error_out) *error_out = "fseeko failed on SM8M file";
            return cudaErrorInvalidValue;
        }
        size_t copied = 0;
        while (copied < total_bytes) {
            if (slot_busy[slot]) {
                cudaError_t we = cudaEventSynchronize(done[slot]);
                if (we != cudaSuccess) return we;
                slot_busy[slot] = false;
            }
            const size_t chunk = std::min<size_t>(stage_bytes, total_bytes - copied);
            if (std::fread(pinned[slot], 1, chunk, fp) != chunk) {
                if (error_out) *error_out = "truncated MXFP8 payload during pinned stream";
                return cudaErrorInvalidValue;
            }
            running_crc = crc32_update_bytes(running_crc, pinned[slot], chunk);
            cudaError_t ce = cudaMemcpyAsync(dst_dev + copied, pinned[slot], chunk,
                                             cudaMemcpyHostToDevice, stream);
            if (ce != cudaSuccess) return ce;
            cudaError_t ee = cudaEventRecord(done[slot], stream);
            if (ee != cudaSuccess) return ee;
            slot_busy[slot] = true;
            copied += chunk;
            slot ^= 1;
        }
        return cudaSuccess;
    };

    err = stream_section(hdr.weights_offset, static_cast<size_t>(hdr.weights_bytes), dev.d_weights);
    if (err != cudaSuccess) {
        cleanup(true);
        return err;
    }
    err = stream_section(hdr.scales_offset, static_cast<size_t>(hdr.scales_bytes), dev.d_scales);
    if (err != cudaSuccess) {
        cleanup(true);
        return err;
    }

    err = cudaStreamSynchronize(stream);
    if (err != cudaSuccess) {
        cleanup(true);
        if (error_out) *error_out = "cudaStreamSynchronize failed after pinned DMA";
        return err;
    }
    slot_busy[0] = false;
    slot_busy[1] = false;

    const uint32_t actual_crc = ~running_crc;
    if (actual_crc != hdr.crc32) {
        cleanup(true);
        if (error_out) *error_out = "MXFP8 CRC32 mismatch during pinned stream (VRAM rolled back)";
        return cudaErrorInvalidValue;
    }

    cleanup(false);
    *out = dev;
    return cudaSuccess;
}

L2PersistenceCaps query_l2_persistence_caps(int device) {
    L2PersistenceCaps caps{};
    if (device < 0) {
        if (cudaGetDevice(&device) != cudaSuccess) {
            return caps;
        }
    }
    int l2_bytes = 0;
    int max_persist = 0;
    int max_window = 0;
    if (cudaDeviceGetAttribute(&l2_bytes, cudaDevAttrL2CacheSize, device) == cudaSuccess && l2_bytes > 0) {
        caps.l2_cache_bytes = static_cast<size_t>(l2_bytes);
    }
    if (cudaDeviceGetAttribute(&max_persist, cudaDevAttrMaxPersistingL2CacheSize, device) == cudaSuccess &&
        max_persist > 0) {
        caps.max_persisting_bytes = static_cast<size_t>(max_persist);
    }
    if (cudaDeviceGetAttribute(&max_window, cudaDevAttrMaxAccessPolicyWindowSize, device) == cudaSuccess &&
        max_window > 0) {
        caps.max_window_bytes = static_cast<size_t>(max_window);
    }
    return caps;
}

cudaError_t configure_l2_persisting_size(size_t bytes) {
    const L2PersistenceCaps caps = query_l2_persistence_caps();
    if (caps.max_persisting_bytes == 0) {
        return cudaSuccess;
    }
    const size_t clamped = std::min(bytes, caps.max_persisting_bytes);
    return cudaDeviceSetLimit(cudaLimitPersistingL2CacheSize, clamped);
}

cudaError_t pin_l2_persisting_window(cudaStream_t stream, void* ptr, size_t bytes, float hit_ratio) {
    if (ptr == nullptr || bytes == 0) {
        return cudaErrorInvalidValue;
    }
    const L2PersistenceCaps caps = query_l2_persistence_caps();
    if (caps.max_persisting_bytes == 0 || caps.max_window_bytes == 0) {
        return cudaSuccess;
    }
    const size_t window_bytes = std::min(bytes, caps.max_window_bytes);
    const float clamped_ratio = std::clamp(hit_ratio, 0.0f, 1.0f);

    cudaStreamAttrValue attr{};
    attr.accessPolicyWindow.base_ptr = ptr;
    attr.accessPolicyWindow.num_bytes = window_bytes;
    attr.accessPolicyWindow.hitRatio = clamped_ratio;
    attr.accessPolicyWindow.hitProp = cudaAccessPropertyPersisting;
    attr.accessPolicyWindow.missProp = cudaAccessPropertyStreaming;
    return cudaStreamSetAttribute(stream, cudaStreamAttributeAccessPolicyWindow, &attr);
}

cudaError_t pin_graph_l2_persisting_window(cudaGraph_t graph, void* ptr, size_t bytes, float hit_ratio) {
    if (graph == nullptr || ptr == nullptr || bytes == 0) {
        return cudaErrorInvalidValue;
    }
    const L2PersistenceCaps caps = query_l2_persistence_caps();
    if (caps.max_persisting_bytes == 0 || caps.max_window_bytes == 0) {
        return cudaSuccess;
    }
    size_t num_nodes = 0;
    cudaError_t err = cudaGraphGetNodes(graph, nullptr, &num_nodes);
    if (err != cudaSuccess || num_nodes == 0) {
        return err;
    }
    std::vector<cudaGraphNode_t> nodes(num_nodes);
    err = cudaGraphGetNodes(graph, nodes.data(), &num_nodes);
    if (err != cudaSuccess) {
        return err;
    }

    cudaKernelNodeAttrValue attr{};
    attr.accessPolicyWindow.base_ptr = ptr;
    attr.accessPolicyWindow.num_bytes = std::min(bytes, caps.max_window_bytes);
    attr.accessPolicyWindow.hitRatio = std::clamp(hit_ratio, 0.0f, 1.0f);
    attr.accessPolicyWindow.hitProp = cudaAccessPropertyPersisting;
    attr.accessPolicyWindow.missProp = cudaAccessPropertyStreaming;

    for (cudaGraphNode_t node : nodes) {
        cudaGraphNodeType ntype = cudaGraphNodeTypeEmpty;
        if (cudaGraphNodeGetType(node, &ntype) == cudaSuccess && ntype == cudaGraphNodeTypeKernel) {
            err = cudaGraphKernelNodeSetAttribute(node, cudaKernelNodeAttributeAccessPolicyWindow, &attr);
            if (err != cudaSuccess) {
                return err;
            }
        }
    }
    return cudaSuccess;
}

cudaError_t reset_l2_persisting_window(cudaStream_t stream) {
    const L2PersistenceCaps caps = query_l2_persistence_caps();
    if (caps.max_persisting_bytes == 0 || caps.max_window_bytes == 0) {
        return cudaSuccess;
    }
    cudaStreamAttrValue attr{};
    attr.accessPolicyWindow.base_ptr = nullptr;
    attr.accessPolicyWindow.num_bytes = 0;
    attr.accessPolicyWindow.hitRatio = 0.0f;
    attr.accessPolicyWindow.hitProp = cudaAccessPropertyNormal;
    attr.accessPolicyWindow.missProp = cudaAccessPropertyNormal;
    cudaError_t err = cudaStreamSetAttribute(stream, cudaStreamAttributeAccessPolicyWindow, &attr);
    if (err != cudaSuccess) {
        return err;
    }
    return cudaCtxResetPersistingL2Cache();
}

}  // namespace symon::cuda
