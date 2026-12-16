#pragma once

#include <cstdlib>

#if defined(__has_include)
#if __has_include(<nvtx3/nvToolsExt.h>)
#define SYMON_CUDA_HAS_NVTX3 1
#include <nvtx3/nvToolsExt.h>
#endif
#endif

namespace symon::cuda {

inline bool nvtx_enabled() {
    static const bool enabled = []() {
        const char* val = std::getenv("SYMON_NVTX");
        return val != nullptr && val[0] == '1' && val[1] == '\0';
    }();
    return enabled;
}

class NvtxScope {
public:
    explicit NvtxScope(const char* label) : active_(nvtx_enabled()) {
#if defined(SYMON_CUDA_HAS_NVTX3)
        if (active_) {
            nvtxRangePushA(label);
        }
#else
        (void)label;
#endif
    }

    ~NvtxScope() {
#if defined(SYMON_CUDA_HAS_NVTX3)
        if (active_) {
            nvtxRangePop();
        }
#endif
    }

    NvtxScope(const NvtxScope&) = delete;
    NvtxScope& operator=(const NvtxScope&) = delete;

private:
    bool active_;
};

}  // namespace symon::cuda
