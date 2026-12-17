#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#if defined(__CUDACC__)
#include <cuda_fp8.h>
#define SYMON_HD __host__ __device__ __forceinline__
#else
#define SYMON_HD inline
#endif

namespace symon::cuda {

constexpr uint32_t kFormatMagic = 0x4D384D53u;  // "SM8M" (Symon MXFP8 v1)
constexpr uint32_t kFormatVersion = 1u;
constexpr uint32_t kBlockSizeK = 32u;
constexpr size_t kVramAlignBytes = 128u;
constexpr float kFp8E4M3Max = 448.0f;

SYMON_HD size_t align_up(size_t value, size_t alignment) {
    return (value + alignment - 1u) & ~(alignment - 1u);
}

SYMON_HD uint32_t pad_k(uint32_t cols) {
    return ((cols + kBlockSizeK - 1u) / kBlockSizeK) * kBlockSizeK;
}

SYMON_HD uint32_t num_k_blocks(uint32_t cols) {
    return pad_k(cols) / kBlockSizeK;
}

// OCP MX UE8M0 scale decode: e in 0..254 -> 2^(e - 127). 0xFF is NaN and never emitted.
SYMON_HD float ue8m0_to_float(uint8_t e) {
    const uint32_t bits = (e == 0u) ? 0x00400000u : (static_cast<uint32_t>(e) << 23);
#if defined(__CUDA_ARCH__)
    return __uint_as_float(bits);
#else
    float out = 0.0f;
    std::memcpy(&out, &bits, sizeof(out));
    return out;
#endif
}

// Exact ceiling power-of-2 scale exponent: e = clamp(127 + ceil(log2(amax / 448)), 0, 254).
// All-zero (or non-positive) blocks store 0x00. On Blackwell (sm_100+/sm_120a) executes native
// hardware PTX `cvt.rp.satfinite.ue8m0x2.f32` via `__nv_cvt_float_to_e8m0`.
SYMON_HD uint8_t ue8m0_from_amax(float amax) {
    if (!(amax > 0.0f)) {
        return 0u;
    }
#if defined(__CUDA_ARCH__)
    if (!isfinite(amax)) {
        return 254u;
    }
    const float ratio = amax / kFp8E4M3Max;
#if (__CUDA_ARCH__ >= 1000)
    const uint8_t e = static_cast<uint8_t>(
        __nv_cvt_float_to_e8m0(ratio, __NV_SATFINITE, cudaRoundPosInf));
    return (e >= 254u) ? 254u : e;
#else
    int exp2_val = 0;
    const float mant = frexpf(ratio, &exp2_val);
    const int ceil_log2 = (mant == 0.5f) ? (exp2_val - 1) : exp2_val;
    const int biased = 127 + ceil_log2;
    if (biased <= 0) {
        return 0u;
    }
    if (biased >= 254) {
        return 254u;
    }
    return static_cast<uint8_t>(biased);
#endif
#else
    if (!std::isfinite(amax)) {
        return 254u;
    }
    const float ratio = amax / kFp8E4M3Max;
    int exp2_val = 0;
    const float mant = std::frexp(ratio, &exp2_val);
    // ratio = mant * 2^exp2_val with mant in [0.5, 1.0).
    // If mant == 0.5, ratio is an exact power of two: 2^(exp2_val - 1).
    const int ceil_log2 = (mant == 0.5f) ? (exp2_val - 1) : exp2_val;
    const int biased = 127 + ceil_log2;
    if (biased <= 0) {
        return 0u;
    }
    if (biased >= 254) {
        return 254u;
    }
    return static_cast<uint8_t>(biased);
#endif
}

struct MatrixSpec {
    uint32_t rows = 0;
    uint32_t cols = 0;
    uint32_t cols_pad = 0;
    uint32_t flags = 0;

    static MatrixSpec make(uint32_t m, uint32_t k, uint32_t fl = 0) {
        return MatrixSpec{m, k, pad_k(k), fl};
    }

    size_t k_blocks() const { return static_cast<size_t>(cols_pad) / kBlockSizeK; }
    size_t weights_bytes() const { return static_cast<size_t>(rows) * static_cast<size_t>(cols_pad); }
    size_t scales_bytes() const { return static_cast<size_t>(rows) * k_blocks(); }
    size_t aligned_weights_bytes() const { return align_up(weights_bytes(), kVramAlignBytes); }
    size_t aligned_scales_bytes() const { return align_up(scales_bytes(), kVramAlignBytes); }
};

struct alignas(8) FileHeader {
    uint32_t magic;
    uint32_t version;
    uint32_t rows;
    uint32_t cols;
    uint32_t cols_pad;
    uint32_t flags;
    uint64_t weights_offset;
    uint64_t weights_bytes;
    uint64_t scales_offset;
    uint64_t scales_bytes;
    uint32_t crc32;
    uint32_t reserved;
};

static_assert(sizeof(FileHeader) == 64, "Symon MXFP8 FileHeader must be exactly 64 bytes");

struct HostMXFP8Matrix {
    MatrixSpec spec;
    std::vector<uint8_t> weights;
    std::vector<uint8_t> scales;
};

uint32_t crc32_update_bytes(uint32_t running_crc, const uint8_t* data, size_t len);

uint32_t compute_mxfp8_crc32(const uint8_t* weights, size_t weights_bytes,
                             const uint8_t* scales, size_t scales_bytes);

bool save_mxfp8_file(const std::string& path, const HostMXFP8Matrix& matrix,
                     std::string* error_out = nullptr);

bool load_mxfp8_file(const std::string& path, HostMXFP8Matrix* out,
                     std::string* error_out = nullptr);

}  // namespace symon::cuda
