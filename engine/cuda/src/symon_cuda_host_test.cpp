#include "symon_cuda/format.hpp"
#include "symon_cuda/kv_cache.hpp"

#include <cfloat>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <limits>
#include <string>
#include <vector>

using namespace symon::cuda;

namespace {

#define EXPECT(cond, msg)                                                              \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            std::fprintf(stderr, "HOST TEST FAIL (%s:%d): %s\n", __FILE__, __LINE__,   \
                         (msg));                                                       \
            return 1;                                                                  \
        }                                                                              \
    } while (0)

}  // namespace

int main() {
    // 1. K padding and alignment math (ViT K=4304 -> K_pad=4320).
    EXPECT(pad_k(1) == 32u, "pad_k(1) must be 32");
    EXPECT(pad_k(32) == 32u, "pad_k(32) must be 32");
    EXPECT(pad_k(4304) == 4320u, "pad_k(4304) must be 4320");
    EXPECT(num_k_blocks(4304) == 135u, "num_k_blocks(4304) must be 135");
    EXPECT(align_up(1, 128) == 128u, "align_up(1, 128) must be 128");
    EXPECT(align_up(128, 128) == 128u, "align_up(128, 128) must be 128");

    // 2. UE8M0 scale encode/decode invariants (exact ceiling power-of-2, never 0xFF).
    EXPECT(ue8m0_from_amax(0.0f) == 0u, "zero block must store UE8M0 0x00");
    EXPECT(ue8m0_from_amax(448.0f) == 127u, "amax=448 -> scale=1.0 -> e=127");
    EXPECT(ue8m0_to_float(127u) == 1.0f, "UE8M0(127) must decode to 1.0");
    EXPECT(ue8m0_from_amax(448.1f) == 128u, "amax>448 must round UP to e=128 (scale=2.0)");
    EXPECT(ue8m0_to_float(128u) == 2.0f, "UE8M0(128) must decode to 2.0");
    const uint8_t typical = ue8m0_from_amax(0.0448f);  // ratio = 1e-4 -> 2^-13 -> e=114
    EXPECT(typical == 114u, "typical transformer block amax=0.0448 -> e=114");
    EXPECT(std::fabs(ue8m0_to_float(typical) - std::ldexp(1.0f, -13)) == 0.0f, "UE8M0(114) == 2^-13");
    EXPECT(ue8m0_from_amax(FLT_MAX) == 247u, "FLT_MAX / 448 -> ceil_log2=120 -> e=247");
    EXPECT(ue8m0_from_amax(std::numeric_limits<float>::infinity()) == 254u, "+Inf must clamp to 254, never 0xFF");
    EXPECT(ue8m0_from_amax(std::numeric_limits<float>::quiet_NaN()) == 0u, "NaN amax must return 0x00, never 0xFF");

    // 2b. Slice-by-4 IEEE 802.3 CRC32 canonical test vector ("123456789" -> 0xCBF43926).
    const uint8_t check_vec[9] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
    EXPECT(compute_mxfp8_crc32(check_vec, 9, nullptr, 0) == 0xCBF43926u,
           "IEEE 802.3 CRC32('123456789') must equal 0xCBF43926");
    EXPECT(compute_mxfp8_crc32(check_vec, 5, check_vec + 5, 4) == 0xCBF43926u,
           "Split weights+scales CRC32 must match contiguous CRC32");

    // 3. SM8M binary file round-trip + CRC32 tamper detection (CPU-only).
    HostMXFP8Matrix mat;
    mat.spec = MatrixSpec::make(4, 35);
    EXPECT(mat.spec.cols_pad == 64u, "cols_pad for 35 must be 64");
    mat.weights.assign(mat.spec.weights_bytes(), 0x38u);
    mat.scales.assign(mat.spec.scales_bytes(), 114u);

    const std::string tmp = "/tmp/symon_cuda_host_test.sm8m";
    std::string err;
    EXPECT(save_mxfp8_file(tmp, mat, &err), "save_mxfp8_file failed");

    HostMXFP8Matrix loaded;
    EXPECT(load_mxfp8_file(tmp, &loaded, &err), "load_mxfp8_file failed");
    EXPECT(loaded.spec.rows == 4u && loaded.spec.cols == 35u && loaded.spec.cols_pad == 64u, "dims mismatch");
    EXPECT(loaded.weights == mat.weights && loaded.scales == mat.scales, "payload mismatch");

    // Flip 1 byte in weights and verify CRC32 rejects corruption.
    {
        FILE* fp = std::fopen(tmp.c_str(), "r+b");
        EXPECT(fp != nullptr, "failed to open temp file for tamper test");
        std::fseek(fp, 128, SEEK_SET);
        const unsigned char flipped = 0x39u;
        std::fwrite(&flipped, 1, 1, fp);
        std::fclose(fp);
    }
    HostMXFP8Matrix tampered;
    EXPECT(!load_mxfp8_file(tmp, &tampered, &err), "tampered SM8M must fail CRC32 check");
    std::filesystem::remove(tmp);

    // 4. 4-partition RTX 5070 Ti VRAM budget sum == 16,303 MiB (15.92 GiB).
    const size_t total_budget =
        default_partition_budget_bytes(PartitionId::Encoder) +
        default_partition_budget_bytes(PartitionId::LlmDecoder) +
        default_partition_budget_bytes(PartitionId::DiffusersDecoder) +
        default_partition_budget_bytes(PartitionId::Auxiliary);
    EXPECT(total_budget == 16303ull * kMiB, "4-partition sum must equal 16,303 MiB");

    // 5. KV cache spec geometry & alignment invariants.
    KvCacheSpec kv{32, 4096, 8, 128};
    EXPECT(kv.valid(), "standard 32L/4k/8kv/128d KvCacheSpec must be valid");
    EXPECT(kv.token_stride_elems() == 1024u, "token stride must be 8 * 128");
    EXPECT(kv.total_vram_bytes() == 1024ull * kMiB, "32L * 4096 * 8 * 128 * fp32 * 2 == 1024 MiB");
    KvCacheSpec bad_kv{32, 4096, 8, 40};  // not multiple of 32
    EXPECT(!bad_kv.valid(), "non-multiple-of-32 head_dim must be rejected");

    std::printf("SYMON_CUDA_HOST_TESTS_OK\n");
    return 0;
}
