#include "symon_cuda/format.hpp"

#include <fstream>

namespace symon::cuda {

namespace {

uint32_t crc32_update(uint32_t crc, const uint8_t* data, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint32_t>(data[i]);
        for (int b = 0; b < 8; ++b) {
            const uint32_t mask = -(crc & 1u);
            crc = (crc >> 1) ^ (0xEDB88320u & mask);
        }
    }
    return crc;
}

}  // namespace

uint32_t compute_mxfp8_crc32(const uint8_t* weights, size_t weights_bytes,
                             const uint8_t* scales, size_t scales_bytes) {
    uint32_t crc = 0xFFFFFFFFu;
    if (weights != nullptr && weights_bytes > 0) {
        crc = crc32_update(crc, weights, weights_bytes);
    }
    if (scales != nullptr && scales_bytes > 0) {
        crc = crc32_update(crc, scales, scales_bytes);
    }
    return ~crc;
}

bool save_mxfp8_file(const std::string& path, const HostMXFP8Matrix& matrix,
                     std::string* error_out) {
    const MatrixSpec& s = matrix.spec;
    if (s.rows == 0 || s.cols == 0 || s.cols_pad != pad_k(s.cols)) {
        if (error_out) *error_out = "invalid MatrixSpec dimensions or cols_pad";
        return false;
    }
    if (matrix.weights.size() != s.weights_bytes() || matrix.scales.size() != s.scales_bytes()) {
        if (error_out) *error_out = "host buffer sizes do not match MatrixSpec";
        return false;
    }

    const uint64_t weights_off = align_up(sizeof(FileHeader), kVramAlignBytes);
    const uint64_t scales_off = align_up(weights_off + matrix.weights.size(), kVramAlignBytes);

    FileHeader hdr{};
    hdr.magic = kFormatMagic;
    hdr.version = kFormatVersion;
    hdr.rows = s.rows;
    hdr.cols = s.cols;
    hdr.cols_pad = s.cols_pad;
    hdr.flags = s.flags;
    hdr.weights_offset = weights_off;
    hdr.weights_bytes = matrix.weights.size();
    hdr.scales_offset = scales_off;
    hdr.scales_bytes = matrix.scales.size();
    hdr.crc32 = compute_mxfp8_crc32(matrix.weights.data(), matrix.weights.size(),
                                    matrix.scales.data(), matrix.scales.size());
    hdr.reserved = 0;

    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) {
        if (error_out) *error_out = "failed to open output file for writing";
        return false;
    }

    out.write(reinterpret_cast<const char*>(&hdr), sizeof(hdr));
    const std::vector<char> pad_a(static_cast<size_t>(weights_off - sizeof(hdr)), 0);
    if (!pad_a.empty()) {
        out.write(pad_a.data(), static_cast<std::streamsize>(pad_a.size()));
    }
    out.write(reinterpret_cast<const char*>(matrix.weights.data()),
              static_cast<std::streamsize>(matrix.weights.size()));
    const size_t gap = static_cast<size_t>(scales_off - (weights_off + matrix.weights.size()));
    if (gap > 0) {
        const std::vector<char> pad_b(gap, 0);
        out.write(pad_b.data(), static_cast<std::streamsize>(pad_b.size()));
    }
    out.write(reinterpret_cast<const char*>(matrix.scales.data()),
              static_cast<std::streamsize>(matrix.scales.size()));
    out.flush();
    if (!out.good()) {
        if (error_out) *error_out = "write failed while saving MXFP8 file";
        return false;
    }
    return true;
}

bool load_mxfp8_file(const std::string& path, HostMXFP8Matrix* out,
                     std::string* error_out) {
    if (out == nullptr) {
        if (error_out) *error_out = "null output pointer";
        return false;
    }
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        if (error_out) *error_out = "failed to open MXFP8 file";
        return false;
    }

    FileHeader hdr{};
    in.read(reinterpret_cast<char*>(&hdr), sizeof(hdr));
    if (!in.good()) {
        if (error_out) *error_out = "truncated MXFP8 header";
        return false;
    }
    if (hdr.magic != kFormatMagic || hdr.version != kFormatVersion) {
        if (error_out) *error_out = "invalid MXFP8 magic or unsupported version";
        return false;
    }
    if (hdr.rows == 0 || hdr.cols == 0 || hdr.cols_pad != pad_k(hdr.cols)) {
        if (error_out) *error_out = "corrupt matrix dimensions in MXFP8 header";
        return false;
    }
    const MatrixSpec spec{hdr.rows, hdr.cols, hdr.cols_pad, hdr.flags};
    if (hdr.weights_bytes != spec.weights_bytes() || hdr.scales_bytes != spec.scales_bytes()) {
        if (error_out) *error_out = "header byte lengths do not match dimensions";
        return false;
    }
    if ((hdr.weights_offset % kVramAlignBytes) != 0 || (hdr.scales_offset % kVramAlignBytes) != 0) {
        if (error_out) *error_out = "unaligned section offsets in MXFP8 file";
        return false;
    }

    HostMXFP8Matrix mat;
    mat.spec = spec;
    mat.weights.resize(static_cast<size_t>(hdr.weights_bytes));
    mat.scales.resize(static_cast<size_t>(hdr.scales_bytes));

    in.seekg(static_cast<std::streamoff>(hdr.weights_offset), std::ios::beg);
    in.read(reinterpret_cast<char*>(mat.weights.data()),
            static_cast<std::streamsize>(mat.weights.size()));
    in.seekg(static_cast<std::streamoff>(hdr.scales_offset), std::ios::beg);
    in.read(reinterpret_cast<char*>(mat.scales.data()),
            static_cast<std::streamsize>(mat.scales.size()));
    if (!in.good()) {
        if (error_out) *error_out = "truncated MXFP8 payload";
        return false;
    }

    const uint32_t actual_crc = compute_mxfp8_crc32(mat.weights.data(), mat.weights.size(),
                                                    mat.scales.data(), mat.scales.size());
    if (actual_crc != hdr.crc32) {
        if (error_out) *error_out = "MXFP8 CRC32 mismatch";
        return false;
    }

    *out = std::move(mat);
    return true;
}

}  // namespace symon::cuda
