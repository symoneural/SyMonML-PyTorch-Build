#include "symon_cuda/format.hpp"
#include "symon_cuda/kernels.hpp"
#include "symon_cuda/kv_cache.hpp"
#include "symon_cuda/vram_arena.hpp"

#include <cfloat>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <limits>
#include <random>
#include <string>
#include <vector>

using namespace symon::cuda;

namespace {

#define CHECK_CUDA(expr)                                                                    \
    do {                                                                                    \
        cudaError_t _e = (expr);                                                            \
        if (_e != cudaSuccess) {                                                            \
            std::fprintf(stderr, "CUDA error %d (%s) at %s:%d\n", static_cast<int>(_e),     \
                         cudaGetErrorString(_e), __FILE__, __LINE__);                       \
            return false;                                                                   \
        }                                                                                   \
    } while (0)

struct QualityMetrics {
    double sqnr_db = 0.0;
    double cosine = 0.0;
    double max_abs_err = 0.0;
};

QualityMetrics compare_vectors(const std::vector<float>& ref, const std::vector<float>& got) {
    double sig_sq = 0.0;
    double err_sq = 0.0;
    double dot = 0.0;
    double got_sq = 0.0;
    double max_err = 0.0;
    for (size_t i = 0; i < ref.size(); ++i) {
        const double r = ref[i];
        const double g = got[i];
        const double d = r - g;
        sig_sq += r * r;
        err_sq += d * d;
        dot += r * g;
        got_sq += g * g;
        max_err = std::max(max_err, std::abs(d));
    }
    QualityMetrics m;
    m.max_abs_err = max_err;
    m.sqnr_db = (err_sq > 0.0) ? 10.0 * std::log10(sig_sq / err_sq) : 120.0;
    m.cosine = (sig_sq > 0.0 && got_sq > 0.0) ? (dot / (std::sqrt(sig_sq) * std::sqrt(got_sq))) : 0.0;
    return m;
}

__global__ void eval_ue8m0_kernel(const float* __restrict__ inputs,
                                  uint8_t* __restrict__ outputs,
                                  uint32_t n) {
    const uint32_t idx = blockIdx.x * blockDim.x + threadIdx.x;
    if (idx < n) {
        outputs[idx] = ue8m0_from_amax(inputs[idx]);
    }
}

bool test_blackwell_ue8m0_hw_parity() {
    const std::vector<float> cases = {
        0.0f,
        -0.0f,
        -1.0f,
        1e-40f,
        FLT_MIN,
        1e-35f,
        1e-10f,
        0.0448f,
        224.0f,
        448.0f,
        448.0001f,
        448.1f,
        896.0f,
        1e20f,
        FLT_MAX,
        std::numeric_limits<float>::infinity(),
        std::numeric_limits<float>::quiet_NaN(),
    };
    const uint32_t n = static_cast<uint32_t>(cases.size());

    VramPartitionArena arena(PartitionId::Auxiliary);
    float* d_in = static_cast<float*>(arena.allocate(n * sizeof(float)));
    uint8_t* d_out = static_cast<uint8_t*>(arena.allocate(n * sizeof(uint8_t)));
    if (!d_in || !d_out) {
        std::fprintf(stderr, "FAIL: UE8M0 parity arena alloc failed\n");
        return false;
    }

    CHECK_CUDA(cudaMemcpy(d_in, cases.data(), n * sizeof(float), cudaMemcpyHostToDevice));
    eval_ue8m0_kernel<<<1, 32>>>(d_in, d_out, n);
    CHECK_CUDA(cudaGetLastError());

    std::vector<uint8_t> gpu_out(n, 0u);
    CHECK_CUDA(cudaMemcpy(gpu_out.data(), d_out, n * sizeof(uint8_t), cudaMemcpyDeviceToHost));

    for (uint32_t i = 0; i < n; ++i) {
        const uint8_t host_e = ue8m0_from_amax(cases[i]);
        const uint8_t gpu_e = gpu_out[i];
        if (host_e != gpu_e || gpu_e == 0xFFu) {
            std::fprintf(stderr,
                         "FAIL: UE8M0 GPU-vs-Host mismatch on case[%u]=%g: host=0x%02X gpu=0x%02X\n",
                         i, static_cast<double>(cases[i]), host_e, gpu_e);
            return false;
        }
    }
    std::printf("[VERIFY] Blackwell hardware UE8M0 parity: %u/%u edge cases bit-exact (0xFF never emitted)\n",
                n, n);
    return true;
}

bool test_l2_persistence_window() {
    const L2PersistenceCaps caps = query_l2_persistence_caps();
    std::printf("[VERIFY] L2 Cache Control: L2=%.2f MiB  max_persist=%.2f MiB  max_window=%.2f MiB\n",
                static_cast<double>(caps.l2_cache_bytes) / static_cast<double>(kMiB),
                static_cast<double>(caps.max_persisting_bytes) / static_cast<double>(kMiB),
                static_cast<double>(caps.max_window_bytes) / static_cast<double>(kMiB));

    cudaStream_t stream = nullptr;
    CHECK_CUDA(cudaStreamCreate(&stream));
    VramPartitionArena arena(PartitionId::Auxiliary);
    void* d_hot = arena.allocate(64ull * 1024ull, stream);
    if (!d_hot) {
        cudaStreamDestroy(stream);
        std::fprintf(stderr, "FAIL: L2 persistence test alloc failed\n");
        return false;
    }
    CHECK_CUDA(configure_l2_persisting_size(std::min<size_t>(caps.max_persisting_bytes, 4ull * kMiB)));
    CHECK_CUDA(pin_l2_persisting_window(stream, d_hot, 64ull * 1024ull, 1.0f));
    CHECK_CUDA(cudaMemsetAsync(d_hot, 0, 64ull * 1024ull, stream));
    CHECK_CUDA(cudaStreamSynchronize(stream));
    CHECK_CUDA(reset_l2_persisting_window(stream));
    arena.deallocate(d_hot, stream);
    CHECK_CUDA(cudaStreamDestroy(stream));
    return true;
}

bool test_mxfp8_codec_and_nan_tail(uint32_t rows, uint32_t cols, bool check_file_roundtrip) {
    std::mt19937 rng(20261216u + rows + cols);
    // Realistic BF16 transformer weight scale (~0.02 sigma, where old E4M3 scales underflowed to zero).
    std::normal_distribution<float> w_dist(0.0f, 0.02f);
    std::normal_distribution<float> x_dist(0.0f, 1.0f);

    const MatrixSpec spec = MatrixSpec::make(rows, cols);
    std::vector<float> h_w(static_cast<size_t>(rows) * cols);
    for (float& v : h_w) v = w_dist(rng);
    // Force row 0 block 0 to all-zero to verify zero-block scale handling.
    for (uint32_t c = 0; c < std::min(cols, kBlockSizeK); ++c) h_w[c] = 0.0f;

    // Allocate x with a deliberate NaN-poisoned tail in [cols .. cols_pad) to prove tail masking.
    std::vector<float> h_x(spec.cols_pad, std::numeric_limits<float>::quiet_NaN());
    for (uint32_t c = 0; c < cols; ++c) h_x[c] = x_dist(rng);

    // FP64 host reference GEMV.
    std::vector<float> h_y_ref(rows, 0.0f);
    for (uint32_t r = 0; r < rows; ++r) {
        double acc = 0.0;
        const size_t base = static_cast<size_t>(r) * cols;
        for (uint32_t c = 0; c < cols; ++c) {
            acc += static_cast<double>(h_w[base + c]) * static_cast<double>(h_x[c]);
        }
        h_y_ref[r] = static_cast<float>(acc);
    }

    VramPartitionArena arena(PartitionId::Encoder);
    float* d_w_f32 = static_cast<float*>(arena.allocate(h_w.size() * sizeof(float)));
    float* d_x = static_cast<float*>(arena.allocate(h_x.size() * sizeof(float)));
    float* d_y = static_cast<float*>(arena.allocate(rows * sizeof(float)));
    DeviceMXFP8Matrix dev_mat{};
    if (!d_w_f32 || !d_x || !d_y || allocate_device_mxfp8(arena, spec, &dev_mat) != cudaSuccess) {
        std::fprintf(stderr, "FAIL: arena allocation failed for %ux%u\n", rows, cols);
        return false;
    }

    CHECK_CUDA(cudaMemcpy(d_w_f32, h_w.data(), h_w.size() * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(cudaMemcpy(d_x, h_x.data(), h_x.size() * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(launch_encode_mxfp8(d_w_f32, dev_mat.d_weights, dev_mat.d_scales, rows, cols));

    // Verify 128-byte alignment invariant on separate arrays.
    if ((reinterpret_cast<uintptr_t>(dev_mat.d_weights) % kVramAlignBytes) != 0 ||
        (reinterpret_cast<uintptr_t>(dev_mat.d_scales) % kVramAlignBytes) != 0) {
        std::fprintf(stderr, "FAIL: device MXFP8 arrays are not 128-byte aligned\n");
        return false;
    }

    if (check_file_roundtrip) {
        HostMXFP8Matrix saved;
        CHECK_CUDA(download_mxfp8_matrix(dev_mat, &saved));
        // Confirm zero block stored scale 0x00 and no scale is 0xFF (NaN).
        if (saved.scales[0] != 0u) {
            std::fprintf(stderr, "FAIL: all-zero block scale expected 0x00, got 0x%02X\n", saved.scales[0]);
            return false;
        }
        for (uint8_t s : saved.scales) {
            if (s == 0xFFu) {
                std::fprintf(stderr, "FAIL: forbidden UE8M0 NaN scale 0xFF emitted\n");
                return false;
            }
        }
        const std::string tmp_path = "/tmp/symon_mxfp8_verify.sm8m";
        std::string io_err;
        if (!save_mxfp8_file(tmp_path, saved, &io_err)) {
            std::fprintf(stderr, "FAIL: save_mxfp8_file: %s\n", io_err.c_str());
            return false;
        }
        HostMXFP8Matrix loaded;
        if (!load_mxfp8_file(tmp_path, &loaded, &io_err)) {
            std::fprintf(stderr, "FAIL: load_mxfp8_file: %s\n", io_err.c_str());
            std::filesystem::remove(tmp_path);
            return false;
        }
        std::filesystem::remove(tmp_path);
        if (loaded.weights != saved.weights || loaded.scales != saved.scales) {
            std::fprintf(stderr, "FAIL: SM8M file round-trip byte mismatch\n");
            return false;
        }
        CHECK_CUDA(cudaMemset(dev_mat.d_weights, 0, dev_mat.spec.weights_bytes()));
        CHECK_CUDA(cudaMemset(dev_mat.d_scales, 0, dev_mat.spec.scales_bytes()));
        CHECK_CUDA(upload_mxfp8_matrix(loaded, dev_mat));

        // Verify double-buffered pinned-host streaming loader (CUDA Best Practices §10.1.1-10.1.2)
        // including CRC32 rollback when a byte is tampered.
        const std::string pinned_path = "/tmp/symon_mxfp8_pinned_verify.sm8m";
        if (!save_mxfp8_file(pinned_path, saved, &io_err)) {
            std::fprintf(stderr, "FAIL: save_mxfp8_file(pinned): %s\n", io_err.c_str());
            return false;
        }
        cudaStream_t io_stream = nullptr;
        CHECK_CUDA(cudaStreamCreate(&io_stream));
        DeviceMXFP8Matrix streamed{};
        cudaError_t lerr = load_mxfp8_file_to_device(pinned_path, arena, &streamed, io_stream, &io_err);
        if (lerr != cudaSuccess || !streamed.valid()) {
            std::fprintf(stderr, "FAIL: load_mxfp8_file_to_device failed: %s\n", io_err.c_str());
            cudaStreamDestroy(io_stream);
            std::filesystem::remove(pinned_path);
            return false;
        }
        HostMXFP8Matrix streamed_back;
        CHECK_CUDA(download_mxfp8_matrix(streamed, &streamed_back, io_stream));
        free_device_mxfp8(arena, &streamed, io_stream);
        if (streamed_back.weights != saved.weights || streamed_back.scales != saved.scales) {
            std::fprintf(stderr, "FAIL: pinned streaming loader byte mismatch\n");
            cudaStreamDestroy(io_stream);
            std::filesystem::remove(pinned_path);
            return false;
        }
        // Tamper 1 payload byte and verify CRC32 fails AND arena VRAM is cleanly rolled back.
        const size_t used_before_bad = arena.used_bytes();
        {
            FILE* tfp = std::fopen(pinned_path.c_str(), "r+b");
            if (tfp != nullptr) {
                std::fseek(tfp, 128, SEEK_SET);
                unsigned char b = 0;
                if (std::fread(&b, 1, 1, tfp) == 1) {
                    b ^= 0xFFu;
                    std::fseek(tfp, 128, SEEK_SET);
                    std::fwrite(&b, 1, 1, tfp);
                }
                std::fclose(tfp);
            }
        }
        DeviceMXFP8Matrix bad_streamed{};
        const cudaError_t bad_err =
            load_mxfp8_file_to_device(pinned_path, arena, &bad_streamed, io_stream, &io_err);
        cudaStreamDestroy(io_stream);
        std::filesystem::remove(pinned_path);
        if (bad_err == cudaSuccess || arena.used_bytes() != used_before_bad) {
            std::fprintf(stderr, "FAIL: tampered pinned stream must fail CRC32 and rollback VRAM\n");
            return false;
        }
        std::printf("[VERIFY] Pinned double-buffered SM8M loader: bit-exact H2D DMA + CRC32 rollback verified\n");
    }

    CHECK_CUDA(launch_gemv_mxfp8_f32(dev_mat.d_weights, dev_mat.d_scales, d_x, d_y, rows, cols));
    std::vector<float> h_y_got(rows, 0.0f);
    CHECK_CUDA(cudaMemcpy(h_y_got.data(), d_y, rows * sizeof(float), cudaMemcpyDeviceToHost));

    for (float v : h_y_got) {
        if (!std::isfinite(v)) {
            std::fprintf(stderr, "FAIL: non-finite GEMV output (NaN tail leaked or overflow)\n");
            return false;
        }
    }

    const QualityMetrics q = compare_vectors(h_y_ref, h_y_got);
    std::printf("[VERIFY] MXFP8 %ux%u (K_pad=%u): SQNR=%.2f dB  cos=%.6f  max_err=%.5f  VRAM=%.2f MiB\n",
                rows, cols, spec.cols_pad, q.sqnr_db, q.cosine, q.max_abs_err,
                static_cast<double>(dev_mat.total_vram_bytes()) / static_cast<double>(kMiB));

    if (q.sqnr_db < 30.0 || q.cosine < 0.999) {
        std::fprintf(stderr, "FAIL: MXFP8 accuracy below threshold (SQNR=%.2f dB, cos=%.6f)\n",
                     q.sqnr_db, q.cosine);
        return false;
    }

    // Verify unaligned activation pointer fallback (offset +1 float = 4B, not 16B-aligned) matches aligned result.
    if (rows <= 256 && cols <= 4304) {
        float* d_x_pad = static_cast<float*>(arena.allocate((spec.cols_pad + 1u) * sizeof(float)));
        float* d_y_unaligned = static_cast<float*>(arena.allocate(rows * sizeof(float)));
        if (!d_x_pad || !d_y_unaligned) {
            std::fprintf(stderr, "FAIL: unaligned GEMV test allocation failed\n");
            return false;
        }
        CHECK_CUDA(cudaMemcpy(d_x_pad + 1u, h_x.data(), h_x.size() * sizeof(float), cudaMemcpyHostToDevice));
        CHECK_CUDA(launch_gemv_mxfp8_f32(dev_mat.d_weights, dev_mat.d_scales, d_x_pad + 1u,
                                         d_y_unaligned, rows, cols));
        std::vector<float> h_y_unaligned(rows, 0.0f);
        CHECK_CUDA(cudaMemcpy(h_y_unaligned.data(), d_y_unaligned, rows * sizeof(float), cudaMemcpyDeviceToHost));
        const QualityMetrics qu = compare_vectors(h_y_got, h_y_unaligned);
        if (qu.max_abs_err > 1e-4) {
            std::fprintf(stderr, "FAIL: unaligned GEMV fallback diverged (max_err=%.2e)\n", qu.max_abs_err);
            return false;
        }
        arena.deallocate(d_x_pad);
        arena.deallocate(d_y_unaligned);
    }

    free_device_mxfp8(arena, &dev_mat);
    arena.deallocate(d_w_f32);
    arena.deallocate(d_x);
    arena.deallocate(d_y);
    return true;
}

bool test_core_ops() {
    constexpr uint32_t kRows = 8;
    constexpr uint32_t kDim = 256;
    constexpr float kEps = 1e-6f;
    std::mt19937 rng(42u);
    std::normal_distribution<float> dist(0.0f, 1.0f);

    std::vector<float> h_x(kRows * kDim), h_w(kDim), h_up(kRows * kDim);
    for (float& v : h_x) v = dist(rng);
    for (float& v : h_w) v = 0.5f + 0.5f * dist(rng);
    for (float& v : h_up) v = dist(rng);

    // Reference RMSNorm
    std::vector<float> ref_rms(kRows * kDim);
    for (uint32_t r = 0; r < kRows; ++r) {
        double ss = 0.0;
        for (uint32_t i = 0; i < kDim; ++i) {
            const double v = h_x[r * kDim + i];
            ss += v * v;
        }
        const double inv = 1.0 / std::sqrt(ss / kDim + kEps);
        for (uint32_t i = 0; i < kDim; ++i) {
            ref_rms[r * kDim + i] = static_cast<float>(h_x[r * kDim + i] * inv * h_w[i]);
        }
    }

    // Reference SwiGLU
    std::vector<float> ref_swiglu(kRows * kDim);
    for (size_t i = 0; i < ref_swiglu.size(); ++i) {
        const double g = h_x[i];
        ref_swiglu[i] = static_cast<float>((g / (1.0 + std::exp(-g))) * h_up[i]);
    }

    // Reference RoPE (4 heads x 64 dim, pos=17, theta=1000000)
    constexpr uint32_t kHeads = 4;
    constexpr uint32_t kHeadDim = 64;
    constexpr uint32_t kPos = 17;
    constexpr float kTheta = 1000000.0f;
    std::vector<float> h_qk(kHeads * kHeadDim);
    for (float& v : h_qk) v = dist(rng);
    std::vector<float> ref_rope = h_qk;
    for (uint32_t h = 0; h < kHeads; ++h) {
        for (uint32_t d = 0; d < kHeadDim / 2; ++d) {
            const double freq = std::pow(static_cast<double>(kTheta), -2.0 * d / kHeadDim);
            const double ang = kPos * freq;
            const double c = std::cos(ang);
            const double s = std::sin(ang);
            const double x0 = h_qk[h * kHeadDim + d];
            const double x1 = h_qk[h * kHeadDim + d + kHeadDim / 2];
            ref_rope[h * kHeadDim + d] = static_cast<float>(x0 * c - x1 * s);
            ref_rope[h * kHeadDim + d + kHeadDim / 2] = static_cast<float>(x0 * s + x1 * c);
        }
    }

    VramPartitionArena arena(PartitionId::Auxiliary);
    float* d_x = static_cast<float*>(arena.allocate(h_x.size() * sizeof(float)));
    float* d_w = static_cast<float*>(arena.allocate(h_w.size() * sizeof(float)));
    float* d_up = static_cast<float*>(arena.allocate(h_up.size() * sizeof(float)));
    float* d_out = static_cast<float*>(arena.allocate(h_x.size() * sizeof(float)));
    float* d_qk = static_cast<float*>(arena.allocate(h_qk.size() * sizeof(float)));
    if (!d_x || !d_w || !d_up || !d_out || !d_qk) {
        std::fprintf(stderr, "FAIL: core ops arena alloc failed\n");
        return false;
    }

    CHECK_CUDA(cudaMemcpy(d_x, h_x.data(), h_x.size() * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(cudaMemcpy(d_w, h_w.data(), h_w.size() * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(cudaMemcpy(d_up, h_up.data(), h_up.size() * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(cudaMemcpy(d_qk, h_qk.data(), h_qk.size() * sizeof(float), cudaMemcpyHostToDevice));

    std::vector<float> got(h_x.size());
    CHECK_CUDA(launch_rmsnorm_f32(d_x, d_w, d_out, kRows, kDim, kEps));
    CHECK_CUDA(cudaMemcpy(got.data(), d_out, got.size() * sizeof(float), cudaMemcpyDeviceToHost));
    const QualityMetrics q_rms = compare_vectors(ref_rms, got);

    CHECK_CUDA(launch_swiglu_f32(d_x, d_up, d_out, static_cast<uint32_t>(h_x.size())));
    CHECK_CUDA(cudaMemcpy(got.data(), d_out, got.size() * sizeof(float), cudaMemcpyDeviceToHost));
    const QualityMetrics q_swi = compare_vectors(ref_swiglu, got);

    std::vector<float> got_rope(h_qk.size());
    CHECK_CUDA(launch_rope_f32(d_qk, kHeads, kHeadDim, kPos, kTheta));
    CHECK_CUDA(cudaMemcpy(got_rope.data(), d_qk, got_rope.size() * sizeof(float), cudaMemcpyDeviceToHost));
    const QualityMetrics q_rope = compare_vectors(ref_rope, got_rope);

    std::printf("[VERIFY] Core ops max_err: RMSNorm=%.2e  SwiGLU=%.2e  RoPE=%.2e\n",
                q_rms.max_abs_err, q_swi.max_abs_err, q_rope.max_abs_err);
    if (q_rms.max_abs_err > 1e-4 || q_swi.max_abs_err > 1e-4 || q_rope.max_abs_err > 1e-4) {
        std::fprintf(stderr, "FAIL: core op numerical error exceeded 1e-4\n");
        return false;
    }

    // Exercise scalar tail paths on non-multiple-of-4 lengths (RMSNorm dim=259, SwiGLU n=2051).
    constexpr uint32_t kOddDim = 259;
    std::vector<float> h_ox(kOddDim), h_ow(kOddDim), h_oup(kOddDim);
    for (float& v : h_ox) v = dist(rng);
    for (float& v : h_ow) v = 0.5f + 0.5f * dist(rng);
    for (float& v : h_oup) v = dist(rng);
    double odd_ss = 0.0;
    for (float v : h_ox) odd_ss += static_cast<double>(v) * static_cast<double>(v);
    const double odd_inv = 1.0 / std::sqrt(odd_ss / kOddDim + kEps);
    std::vector<float> ref_odd_rms(kOddDim), ref_odd_swi(kOddDim);
    for (uint32_t i = 0; i < kOddDim; ++i) {
        ref_odd_rms[i] = static_cast<float>(h_ox[i] * odd_inv * h_ow[i]);
        const double g = h_ox[i];
        ref_odd_swi[i] = static_cast<float>((g / (1.0 + std::exp(-g))) * h_oup[i]);
    }
    float* d_ox = static_cast<float*>(arena.allocate(kOddDim * sizeof(float)));
    float* d_ow = static_cast<float*>(arena.allocate(kOddDim * sizeof(float)));
    float* d_oup = static_cast<float*>(arena.allocate(kOddDim * sizeof(float)));
    float* d_oout = static_cast<float*>(arena.allocate(kOddDim * sizeof(float)));
    if (!d_ox || !d_ow || !d_oup || !d_oout) {
        std::fprintf(stderr, "FAIL: odd-dim core ops arena alloc failed\n");
        return false;
    }
    CHECK_CUDA(cudaMemcpy(d_ox, h_ox.data(), kOddDim * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(cudaMemcpy(d_ow, h_ow.data(), kOddDim * sizeof(float), cudaMemcpyHostToDevice));
    CHECK_CUDA(cudaMemcpy(d_oup, h_oup.data(), kOddDim * sizeof(float), cudaMemcpyHostToDevice));
    std::vector<float> got_odd(kOddDim);
    CHECK_CUDA(launch_rmsnorm_f32(d_ox, d_ow, d_oout, 1, kOddDim, kEps));
    CHECK_CUDA(cudaMemcpy(got_odd.data(), d_oout, kOddDim * sizeof(float), cudaMemcpyDeviceToHost));
    const QualityMetrics q_odd_rms = compare_vectors(ref_odd_rms, got_odd);
    CHECK_CUDA(launch_swiglu_f32(d_ox, d_oup, d_oout, kOddDim));
    CHECK_CUDA(cudaMemcpy(got_odd.data(), d_oout, kOddDim * sizeof(float), cudaMemcpyDeviceToHost));
    const QualityMetrics q_odd_swi = compare_vectors(ref_odd_swi, got_odd);
    if (q_odd_rms.max_abs_err > 1e-4 || q_odd_swi.max_abs_err > 1e-4) {
        std::fprintf(stderr, "FAIL: odd-dim tail core op error exceeded 1e-4 (rms=%.2e swi=%.2e)\n",
                     q_odd_rms.max_abs_err, q_odd_swi.max_abs_err);
        return false;
    }

    // Verify strict VRAM partition ceiling enforcement.
    VramPartitionArena tight(PartitionId::Encoder, 1ull * kMiB, 0);
    void* ok_ptr = tight.allocate(512ull * 1024ull);
    void* fail_ptr = tight.allocate(768ull * 1024ull);
    if (ok_ptr == nullptr || fail_ptr != nullptr) {
        std::fprintf(stderr, "FAIL: VRAM partition budget ceiling was not enforced\n");
        return false;
    }
    tight.deallocate(ok_ptr);
    std::printf("[VERIFY] VRAM partition ceiling enforced (1.00 MiB cap blocked over-budget alloc)\n");
    return true;
}

bool test_kv_cache_and_gqa_attention() {
    constexpr uint32_t kLayers = 2;
    constexpr uint32_t kMaxSeq = 640;
    constexpr uint32_t kSeqLen = 513;  // non-multiple of 4 warps to exercise tail striding
    constexpr uint32_t kQHeads = 16;
    constexpr uint32_t kKvHeads = 4;   // 4:1 GQA grouping
    constexpr uint32_t kHeadDim = 128;
    constexpr uint32_t kLayer = 1;

    std::mt19937 rng(20261216u);
    std::normal_distribution<float> dist(0.0f, 0.5f);

    std::vector<float> h_q(kQHeads * kHeadDim);
    for (float& v : h_q) v = dist(rng);

    std::vector<std::vector<float>> h_k(kSeqLen, std::vector<float>(kKvHeads * kHeadDim));
    std::vector<std::vector<float>> h_v(kSeqLen, std::vector<float>(kKvHeads * kHeadDim));
    for (uint32_t t = 0; t < kSeqLen; ++t) {
        for (float& v : h_k[t]) v = dist(rng);
        for (float& v : h_v[t]) v = dist(rng);
    }

    // FP64 two-pass reference GQA attention.
    const double inv_sqrt_d = 1.0 / std::sqrt(static_cast<double>(kHeadDim));
    std::vector<float> h_ref(kQHeads * kHeadDim, 0.0f);
    for (uint32_t qh = 0; qh < kQHeads; ++qh) {
        const uint32_t kvh = qh / (kQHeads / kKvHeads);
        std::vector<double> scores(kSeqLen, 0.0);
        double max_s = -1e300;
        for (uint32_t t = 0; t < kSeqLen; ++t) {
            double dot = 0.0;
            for (uint32_t d = 0; d < kHeadDim; ++d) {
                dot += static_cast<double>(h_q[qh * kHeadDim + d]) *
                       static_cast<double>(h_k[t][kvh * kHeadDim + d]);
            }
            scores[t] = dot * inv_sqrt_d;
            max_s = std::max(max_s, scores[t]);
        }
        double denom = 0.0;
        for (uint32_t t = 0; t < kSeqLen; ++t) {
            scores[t] = std::exp(scores[t] - max_s);
            denom += scores[t];
        }
        for (uint32_t d = 0; d < kHeadDim; ++d) {
            double acc = 0.0;
            for (uint32_t t = 0; t < kSeqLen; ++t) {
                acc += (scores[t] / denom) * static_cast<double>(h_v[t][kvh * kHeadDim + d]);
            }
            h_ref[qh * kHeadDim + d] = static_cast<float>(acc);
        }
    }

    VramPartitionArena aux_arena(PartitionId::Auxiliary);
    KvCacheSpec kv_spec{kLayers, kMaxSeq, kKvHeads, kHeadDim};
    DeviceKvCache kv{};
    if (allocate_device_kv_cache(aux_arena, kv_spec, &kv) != cudaSuccess) {
        std::fprintf(stderr, "FAIL: allocate_device_kv_cache failed\n");
        return false;
    }
    float* d_q = static_cast<float*>(aux_arena.allocate(h_q.size() * sizeof(float)));
    float* d_k_tok = static_cast<float*>(aux_arena.allocate(kKvHeads * kHeadDim * sizeof(float)));
    float* d_v_tok = static_cast<float*>(aux_arena.allocate(kKvHeads * kHeadDim * sizeof(float)));
    float* d_out = static_cast<float*>(aux_arena.allocate(h_q.size() * sizeof(float)));
    if (!d_q || !d_k_tok || !d_v_tok || !d_out) {
        std::fprintf(stderr, "FAIL: GQA attention buffer alloc failed\n");
        return false;
    }

    CHECK_CUDA(cudaMemcpy(d_q, h_q.data(), h_q.size() * sizeof(float), cudaMemcpyHostToDevice));
    for (uint32_t t = 0; t < kSeqLen; ++t) {
        CHECK_CUDA(cudaMemcpy(d_k_tok, h_k[t].data(), h_k[t].size() * sizeof(float), cudaMemcpyHostToDevice));
        CHECK_CUDA(cudaMemcpy(d_v_tok, h_v[t].data(), h_v[t].size() * sizeof(float), cudaMemcpyHostToDevice));
        CHECK_CUDA(launch_kv_cache_append_f32(kv, kLayer, t, d_k_tok, d_v_tok));
    }
    CHECK_CUDA(launch_gqa_decode_attention_f32(d_q, kv, kLayer, kSeqLen, kQHeads, d_out));

    std::vector<float> h_got(h_q.size(), 0.0f);
    CHECK_CUDA(cudaMemcpy(h_got.data(), d_out, h_got.size() * sizeof(float), cudaMemcpyDeviceToHost));

    const QualityMetrics q = compare_vectors(h_ref, h_got);
    std::printf("[VERIFY] KV Cache + GQA Attention (%uQ/%uKV x %ud, seq=%u): max_err=%.2e  cos=%.6f  VRAM=%.2f MiB\n",
                kQHeads, kKvHeads, kHeadDim, kSeqLen, q.max_abs_err, q.cosine,
                static_cast<double>(kv.total_vram_bytes()) / static_cast<double>(kMiB));

    // Also verify partial-warp single-token decode (seq_len=1: warps 1..3 idle)
    // and generic template path (head_dim=64).
    CHECK_CUDA(launch_gqa_decode_attention_f32(d_q, kv, kLayer, 1u, kQHeads, d_out));
    std::vector<float> h_got_seq1(h_q.size(), 0.0f);
    CHECK_CUDA(cudaMemcpy(h_got_seq1.data(), d_out, h_got_seq1.size() * sizeof(float), cudaMemcpyDeviceToHost));
    // For seq_len == 1, softmax weight is strictly 1.0, so output must equal V[t=0] for each head's KV group.
    double seq1_max_err = 0.0;
    for (uint32_t qh = 0; qh < kQHeads; ++qh) {
        const uint32_t kvh = qh / (kQHeads / kKvHeads);
        for (uint32_t d = 0; d < kHeadDim; ++d) {
            const double diff = std::abs(static_cast<double>(h_got_seq1[qh * kHeadDim + d]) -
                                         static_cast<double>(h_v[0][kvh * kHeadDim + d]));
            seq1_max_err = std::max(seq1_max_err, diff);
        }
    }
    if (seq1_max_err > 1e-5) {
        std::fprintf(stderr, "FAIL: GQA seq_len=1 partial-warp error=%.2e\n", seq1_max_err);
        return false;
    }

    // Generic template head_dim=64 smoke check (seq_len=5).
    {
        constexpr uint32_t kDim64 = 64;
        KvCacheSpec kv64_spec{1, 16, 2, kDim64};
        DeviceKvCache kv64{};
        if (allocate_device_kv_cache(aux_arena, kv64_spec, &kv64) != cudaSuccess) {
            std::fprintf(stderr, "FAIL: allocate_device_kv_cache(64) failed\n");
            return false;
        }
        float* d_q64 = static_cast<float*>(aux_arena.allocate(4 * kDim64 * sizeof(float)));
        float* d_k64 = static_cast<float*>(aux_arena.allocate(2 * kDim64 * sizeof(float)));
        float* d_v64 = static_cast<float*>(aux_arena.allocate(2 * kDim64 * sizeof(float)));
        float* d_o64 = static_cast<float*>(aux_arena.allocate(4 * kDim64 * sizeof(float)));
        std::vector<float> h_q64(4 * kDim64, 0.25f), h_k64(2 * kDim64, 0.25f), h_v64(2 * kDim64, 0.5f);
        CHECK_CUDA(cudaMemcpy(d_q64, h_q64.data(), h_q64.size() * sizeof(float), cudaMemcpyHostToDevice));
        CHECK_CUDA(cudaMemcpy(d_k64, h_k64.data(), h_k64.size() * sizeof(float), cudaMemcpyHostToDevice));
        CHECK_CUDA(cudaMemcpy(d_v64, h_v64.data(), h_v64.size() * sizeof(float), cudaMemcpyHostToDevice));
        for (uint32_t t = 0; t < 5u; ++t) {
            CHECK_CUDA(launch_kv_cache_append_f32(kv64, 0u, t, d_k64, d_v64));
        }
        CHECK_CUDA(launch_gqa_decode_attention_f32(d_q64, kv64, 0u, 5u, 4u, d_o64));
        std::vector<float> h_o64(4 * kDim64, 0.0f);
        CHECK_CUDA(cudaMemcpy(h_o64.data(), d_o64, h_o64.size() * sizeof(float), cudaMemcpyDeviceToHost));
        for (float v : h_o64) {
            if (std::abs(v - 0.5f) > 1e-4f) {
                std::fprintf(stderr, "FAIL: GQA head_dim=64 expected 0.5, got %g\n", static_cast<double>(v));
                return false;
            }
        }
        free_device_kv_cache(aux_arena, &kv64);
        aux_arena.deallocate(d_q64);
        aux_arena.deallocate(d_k64);
        aux_arena.deallocate(d_v64);
        aux_arena.deallocate(d_o64);
    }

    free_device_kv_cache(aux_arena, &kv);
    aux_arena.deallocate(d_q);
    aux_arena.deallocate(d_k_tok);
    aux_arena.deallocate(d_v_tok);
    aux_arena.deallocate(d_out);

    if (q.max_abs_err > 1e-4 || q.cosine < 0.99999) {
        std::fprintf(stderr, "FAIL: GQA attention error exceeded threshold (max_err=%.2e, cos=%.6f)\n",
                     q.max_abs_err, q.cosine);
        return false;
    }
    return true;
}

bool run_benchmark(uint32_t rows, uint32_t cols, int iters) {
    // Rotate across 4 distinct weight matrices (> 100 MiB > RTX 5070 Ti 48 MiB L2)
    // so we measure true cold-L2 GDDR7 DRAM bandwidth rather than L2 cache hits.
    constexpr int kLayers = 4;
    const MatrixSpec spec = MatrixSpec::make(rows, cols);
    VramPartitionArena arena(PartitionId::LlmDecoder);
    DeviceMXFP8Matrix layers[kLayers]{};
    float* d_x = static_cast<float*>(arena.allocate(spec.cols_pad * sizeof(float)));
    float* d_y = static_cast<float*>(arena.allocate(rows * sizeof(float)));
    if (!d_x || !d_y) {
        std::fprintf(stderr, "FAIL: benchmark vector allocation failed\n");
        return false;
    }
    for (int l = 0; l < kLayers; ++l) {
        if (allocate_device_mxfp8(arena, spec, &layers[l]) != cudaSuccess) {
            std::fprintf(stderr, "FAIL: benchmark layer %d allocation failed\n", l);
            return false;
        }
        CHECK_CUDA(cudaMemset(layers[l].d_weights, static_cast<int>(0x38 + l), spec.weights_bytes()));
        CHECK_CUDA(cudaMemset(layers[l].d_scales, 120 + l, spec.scales_bytes()));
    }
    CHECK_CUDA(cudaMemset(d_x, 0, spec.cols_pad * sizeof(float)));

    cudaStream_t stream = nullptr;
    CHECK_CUDA(cudaStreamCreate(&stream));

    // Pin repeatedly read activation vector d_x in Blackwell's persisting L2 set-aside window.
    const size_t x_bytes = spec.cols_pad * sizeof(float);
    CHECK_CUDA(configure_l2_persisting_size(std::max<size_t>(x_bytes * 4u, 1ull * kMiB)));
    CHECK_CUDA(pin_l2_persisting_window(stream, d_x, x_bytes, 1.0f));

    // Warmup
    for (int i = 0; i < kLayers * 2; ++i) {
        const auto& m = layers[i % kLayers];
        CHECK_CUDA(launch_gemv_mxfp8_f32(m.d_weights, m.d_scales, d_x, d_y, rows, cols, stream));
    }
    CHECK_CUDA(cudaStreamSynchronize(stream));

    cudaEvent_t t0, t1;
    CHECK_CUDA(cudaEventCreate(&t0));
    CHECK_CUDA(cudaEventCreate(&t1));

    // Round iters to a multiple of kLayers so stream and graph execute the exact same sequence.
    const int total_calls = std::max(kLayers, (iters / kLayers) * kLayers);
    const int graph_launches = total_calls / kLayers;

    // Stream launch timing (rotating across all 4 layers -> cold L2 / true GDDR7)
    CHECK_CUDA(cudaEventRecord(t0, stream));
    for (int i = 0; i < total_calls; ++i) {
        const auto& m = layers[i % kLayers];
        CHECK_CUDA(launch_gemv_mxfp8_f32(m.d_weights, m.d_scales, d_x, d_y, rows, cols, stream));
    }
    CHECK_CUDA(cudaEventRecord(t1, stream));
    CHECK_CUDA(cudaEventSynchronize(t1));
    float stream_ms = 0.0f;
    CHECK_CUDA(cudaEventElapsedTime(&stream_ms, t0, t1));

    // CUDA Graph capture + replay timing (4-layer decode micro-graph, cold L2)
    cudaGraph_t graph = nullptr;
    cudaGraphExec_t graph_exec = nullptr;
    CHECK_CUDA(cudaStreamBeginCapture(stream, cudaStreamCaptureModeGlobal));
    for (int l = 0; l < kLayers; ++l) {
        CHECK_CUDA(launch_gemv_mxfp8_f32(layers[l].d_weights, layers[l].d_scales, d_x, d_y, rows, cols, stream));
    }
    CHECK_CUDA(cudaStreamEndCapture(stream, &graph));
    CHECK_CUDA(pin_graph_l2_persisting_window(graph, d_x, x_bytes, 1.0f));
    CHECK_CUDA(cudaGraphInstantiate(&graph_exec, graph, 0));

    CHECK_CUDA(cudaEventRecord(t0, stream));
    for (int i = 0; i < graph_launches; ++i) {
        CHECK_CUDA(cudaGraphLaunch(graph_exec, stream));
    }
    CHECK_CUDA(cudaEventRecord(t1, stream));
    CHECK_CUDA(cudaEventSynchronize(t1));
    float graph_ms = 0.0f;
    CHECK_CUDA(cudaEventElapsedTime(&graph_ms, t0, t1));

    const double bytes_per_call = static_cast<double>(spec.weights_bytes() + spec.scales_bytes() +
                                                      cols * sizeof(float) + rows * sizeof(float));
    const double stream_us = (stream_ms * 1000.0) / total_calls;
    const double graph_us = (graph_ms * 1000.0) / total_calls;
    const double stream_gbps = (bytes_per_call / 1e9) / (stream_us / 1e6);
    const double graph_gbps = (bytes_per_call / 1e9) / (graph_us / 1e6);

    const VramUsageSnapshot snap = arena.snapshot();
    std::printf("[BENCH] Cold-L2 MXFP8 GEMV %d x (%ux%u) (%.2f MiB working set > 48 MiB L2):\n"
                "        Stream:     %7.2f us/layer  |  %6.1f GB/s effective GDDR7\n"
                "        CUDA Graph: %7.2f us/layer  |  %6.1f GB/s effective GDDR7\n"
                "        Partition '%s' peak VRAM: %.2f / %.2f MiB (device free: %.0f / %.0f MiB)\n",
                kLayers, rows, cols,
                static_cast<double>(kLayers * (spec.weights_bytes() + spec.scales_bytes())) / static_cast<double>(kMiB),
                stream_us, stream_gbps,
                graph_us, graph_gbps,
                partition_name(arena.id()),
                static_cast<double>(snap.peak_bytes) / static_cast<double>(kMiB),
                static_cast<double>(snap.budget_bytes) / static_cast<double>(kMiB),
                static_cast<double>(snap.device_free_bytes) / static_cast<double>(kMiB),
                static_cast<double>(snap.device_total_bytes) / static_cast<double>(kMiB));

    cudaGraphExecDestroy(graph_exec);
    cudaGraphDestroy(graph);
    cudaEventDestroy(t0);
    cudaEventDestroy(t1);
    reset_l2_persisting_window(stream);
    cudaStreamDestroy(stream);
    for (int l = 0; l < kLayers; ++l) {
        free_device_mxfp8(arena, &layers[l]);
    }
    arena.deallocate(d_x);
    arena.deallocate(d_y);
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    bool do_verify = true;
    bool do_bench = false;
    int iters = 200;
    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--bench") == 0) {
            do_bench = true;
        } else if (std::strcmp(argv[i], "--bench-only") == 0) {
            do_verify = false;
            do_bench = true;
        } else if (std::strcmp(argv[i], "--iters") == 0 && i + 1 < argc) {
            iters = std::max(10, std::atoi(argv[++i]));
        }
    }

    int dev_count = 0;
    if (cudaGetDeviceCount(&dev_count) != cudaSuccess || dev_count <= 0) {
        std::fprintf(stderr, "No CUDA GPU detected.\n");
        return 2;
    }
    cudaDeviceProp prop{};
    cudaGetDeviceProperties(&prop, 0);
    std::printf("Symon CUDA Engine v0.1.0 | GPU: %s (sm_%d%d, %.2f GiB VRAM)\n",
                prop.name, prop.major, prop.minor,
                static_cast<double>(prop.totalGlobalMem) / (1024.0 * 1024.0 * 1024.0));

    if (do_verify) {
        if (!test_blackwell_ue8m0_hw_parity()) return 1;
        if (!test_l2_persistence_window()) return 1;
        // Test exact multiple-of-128 shape + ViT non-multiple-of-32 shape (K=4304 -> K_pad=4320) with NaN tail.
        if (!test_mxfp8_codec_and_nan_tail(512, 1024, true)) return 1;
        if (!test_mxfp8_codec_and_nan_tail(256, 4304, false)) return 1;
        if (!test_core_ops()) return 1;
        if (!test_kv_cache_and_gqa_attention()) return 1;
    }

    if (do_bench) {
        if (!run_benchmark(5120, 5120, iters)) return 1;
    }

    std::printf("SYMON_CUDA_OK\n");
    return 0;
}
