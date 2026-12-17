#include "symon_cuda/vram_arena.hpp"

#include <algorithm>
#include <vector>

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
