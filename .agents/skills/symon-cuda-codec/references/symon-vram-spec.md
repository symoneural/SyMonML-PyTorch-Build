# Symon CUDA `sm_120a` Codec & VRAM Architecture Specification

## 1. Hardware Baseline (Verified Live)

| Property | Value |
| :--- | :--- |
| GPU | NVIDIA GeForce RTX 5070 Ti (Blackwell, `sm_120a`) |
| Usable VRAM (`nvidia-smi`) | `16,303 MiB` = **`15.92 GiB`** (`17.10` decimal GB) |
| CUDA Toolkit (`nvcc`) | `13.4` (`V13.4.92`) |
| NVIDIA Driver / KMD | `615.71.10` |
| Warp Size / Cache Line | `32` threads per warp / `128`-byte GDDR7 cache line |
| System RAM (Host) | `94 GiB` DDR4 (offline quantization / CPU staging only) |
| Existing SymonStack `.venv` | `torch 2.15.0+cu132`, `bitsandbytes 0.51.0`, `peft 0.22.0`, `transformers 5.27.0` |

## 2. Locked Format Specification (v1)

### 2.1 1-Byte Numeric Formats Reference
- **`FP8 E4M3`** (`1` sign + `4` exponent + `3` mantissa = `8` bits): Range `±448`, smooth mantissa steps, native Blackwell `sm_120a` Tensor Core support. **Primary weight format.** *(Was also the scale format until 2026-12-15; see §2.2.)*
- **`FP8 E5M2`** (`1S + 5E + 2M`): Range `±57,344`, coarser steps; suited for backward-pass gradients.
- **`INT8`** (`-127..+127`): Uniform linear spacing; simpler integer math, weaker near-zero resolution than `E4M3`.
- **`E8M0`** (`0S + 8E + 0M`): Positive power-of-2 exponent only (`2^-127..2^127`); scale-only format (OCP microscaling). **Primary scale format (v1, since 2026-12-15)** for `FP8 E4M3` weights.
- **`1-Byte Pair-LUT`**: `uint8_t` (`0..255`) indexes a 256-entry shared-memory codebook returning 2 weights (`float2`/`bf16x2`) with zero sub-byte bit-shifting (`4.25` effective bpw with a 1-byte scale per 32 params; scale format still open, see §5 item 5).

### 2.2 Block, Scale, and Memory Layout
- **Block geometry:** `1` row high × `32` columns wide (horizontal along inner dot-product dimension `K`).
  - Example (`5,120 × 5,120` matrix): `5,120` blocks high × `160` blocks wide (`819,200` blocks).
  - Dot-product factoring:
    $$y_i = \sum_{b=0}^{K_{pad}/32 - 1} \text{scale}_{i,b} \cdot \left(\sum_{j=0}^{31} q_{i,\,32b+j} \cdot x_{32b+j}\right), \qquad \text{scale}_{i,b} = 2^{\,e_{i,b} - 127}$$
  - Rescaling occurs **once every `32` elements** (whenever the scale boundary is crossed); partial sums accumulate in `FP32` / `INT32` registers (zero overflow risk). Applying an `E8M0` scale is an exponent add: exact, no rounding.
- **K padding:** `K_pad = 32 · ⌈K / 32⌉`. The encoder writes zero weights (E4M3 `0x00`) into columns `K..K_pad − 1`; they enter the last block's `blockmax` as `0`. Padding is under 32 columns, so no block is entirely padding.
  - **Activation-tail requirement:** the activation elements `x[K..K_pad − 1]` that meet the padded columns must be zero (or at least finite), never NaN, Inf or uninitialized memory, because `0 × NaN` and `0 × Inf` are NaN. Kernels read them from a zero-filled activation tail or mask them.
  - Cost: at most `31` bytes per row in `weights[]`; `scales[]` needs `⌈K / 32⌉` bytes per row either way. Example: ViT `mlp.linear_fc2`, `K = 4304 → K_pad = 4320` (`+0.37%` for that tensor).
- **Scale format:** Symmetric **`E8M0`** (OCP MX `UE8M0`; `1` byte per `32` parameters = `+3.125%` VRAM; `8.25` effective bpw). **Not nested** (single-level scales only; no per-tensor multiplier).
  - Encoding: byte `e` encodes `2^(e − 127)` for `e ∈ 0..254`; `0xFF` is NaN and is never emitted.
  - Encoder rule: `e = 127 + ⌈log₂(blockmax / 448)⌉`, clamped to `0..254` (round up, matching `cvt.rp.satfinite.ue8m0x2.f32`), so `|w| / scale ≤ 448` and no element saturates. An all-zero block stores `e = 0x00`.
  - Elements: `q = RNE_E4M3(w / scale)`; dequant `w' = q · 2^(e − 127)`.
  - With `FP8 E4M3` elements and `1×32` `K` blocks this is **MXFP8**, the format the `sm_120` block-scaled Tensor Cores execute natively.
  - *Changed 2026-12-15.* The former scale, `FP8 E4M3` = `blockmax / 448`, underflowed: typical scales `6e-5`–`1.2e-4` sit `16–31×` below E4M3's smallest subnormal (`2⁻⁹`), so round-to-nearest zeroed `99.998–99.9996%` of blocks.
  - Evidence: `tests/benchmarks/codec_scale_survey/` (commit `698d9b9`), 6.1B params across LLM / Encoder / Diffusers stand-ins, weight SQNR vs `BF16`: former E4M3 scale ≈ `0 dB`; **`E8M0` `31.50–31.56 dB`**; E4M3 × per-tensor `FP32` `31.79–31.82 dB` (rejected: breaks not-nested, and no `sm_120` MMA takes E4M3 scales for FP8 elements); ideal `FP32` scale `32.42–32.50 dB`.
  - Hardware references: `cutlass/include/cute/arch/mma_sm120.hpp:2763` (`kind::mxf8f6f4.block_scale…e4m3.e4m3.f32.ue8m0`; the only `ue4m3` MMA is `kind::mxf4nvf4`, FP4 elements, line `3216`), `cutlass/include/cutlass/float8.h:1392` (`mx_float8_t::ScaleFactorType = float_ue8m0_t`), `TransformerEngine/transformer_engine/common/util/ptx_arch_spec.cuh:72–78` (`cvt.rp.satfinite.ue8m0x2.f32`).
- **VRAM placement:** **Separate parallel arrays** (Structure of Arrays):
  - `uint8_t weights[M * K_pad]` — 128-byte aligned (4 contiguous 32-byte blocks = 1 exact GDDR7 cache line).
  - `uint8_t scales[M * (K_pad / 32)]` — 128-byte aligned parallel `E8M0` scale array. **PROVISIONAL:** the `sm_120` block-scaled MMA path expects CUTLASS's interleaved scale-factor layout (`cutlass/include/cutlass/detail/sm100_blockscaled_layout.hpp:49` `Sm1xxBlockScaledBasicChunk`: 128 rows × 4 scale bytes per atom; `79c_…_gemm.cu:155` "Scale Factor tensors have an interleaved layout"), not this row-major order. Same bytes, different order; see §5 item 6.
- **Sparse outlier lane (weight-matrix internal only):**
  - Default: **None (100% dense)** for `1 weight/byte` `FP8 E4M3` layers.
  - Optional 2-stage layout (when needed): zero extracted extreme weights (`~0.25%`) inside `weights[]` so Pass 1 stays branchless, and accumulate row-grouped `(uint16_t col, __nv_bfloat16 val)` in a tiny Pass 2 (`+1–2%` VRAM).
  - *Never confuse with inter-component mapping:* routing from `Encoder` -> `LLM / Diffusers / Tools` uses the **Shared Handoff Buffer + tiny `BF16` Projectors**.

## 3. Co-Resident 4-Partition VRAM Ledger (`15.92 GiB`)

| Partition | Format & Block Spec | VRAM Budget | Capacity Notes |
| :--- | :--- | :---: | :--- |
| **1. Standalone Encoder** | `FP8 E4M3` (`1 weight/byte`), `1×32`, `E8M0` scale, dense, separate arrays | **`1.50 GiB`** | Holds `~1.5B` shared bidirectional/prefix encoder |
| **2. LLM Decoder** | `1-byte` Pair-LUT (`2 weights/byte`) or `FP8 E4M3` (`1 weight/byte`), `1×32`, 1-byte scale (`E8M0` for `FP8 E4M3`; Pair-LUT scale format open, §5 item 5) | **`7.50 GiB`** | Holds `14B` (`Qwen3-14B` = `7.31 GiB`) in Pair-LUT, or `~7.7B` in `1 weight/byte` |
| **3. Diffusers Decoder** | `FP8 E4M3` (`1 weight/byte`), `1×32`, `E8M0` scale + `BF16` VAE | **`3.50 GiB`** | Holds `~2.6B` UNet/DiT + VAE + high-res latents |
| **4. Auxiliary Driver** | `FP8` 8k KV cache + `BF16` projectors/router + handoff buffer + CUDA + KDE Desktop | **`3.42 GiB`** | Includes `~1.00 GiB` KDE desktop (`~0.02 GiB` in Compute mode -> `+0.98 GiB` extra headroom) |
| **Total** | **100% GPU-Resident** | **`15.92 GiB`** | `1.50 + 7.50 + 3.50 + 3.42 = 15.92 GiB` |

*(Shared Handoff Buffer at 8,192 tokens × 2,048 dim × `BF16` = `32 MiB` = `0.03 GiB`; each `BF16` projector MLP = `~16–32 MiB`.)*

## 4. Reference Compile & Profile Commands (CUDA 13.4 / `sm_120a`)

```bash
# Compile a standalone custom CUDA sm_120a test kernel against pinned CUTLASS + CCCL headers
nvcc -O3 -std=c++20 -arch=sm_120a \
  -I/home/google/nvidia-refs/cutlass/include \
  -I/home/google/nvidia-refs/cccl/cub \
  -I/home/google/nvidia-refs/cccl/libcudacxx/include \
  --expt-relaxed-constexpr \
  -o /tmp/symon_codec_bench kernel.cu

# Verify live VRAM allocation & sm_120a device
nvidia-smi --query-gpu=name,compute_cap,memory.total,memory.used,memory.free --format=csv

# Kernel memory-bandwidth & warp stall profiling (when GPU is idle)
ncu --set full --target-processes all /tmp/symon_codec_bench
```

## 5. Open Next Design Steps (Proceed One at a Time)
1. **Encoder Pre-Transform:** None vs. Hadamard/channel smoothing before `FP8 E4M3` encoding.
2. **Encoder Quantization Math:** Direct `amax`-scaled `FP8 E4M3` rounding vs. learned 256-entry Pair-LUT k-means.
3. **Encoder Error Compensation:** Independent block rounding vs. row-wise error feedback.
4. **Decoder Kernel Architecture:** Fused register-level `sm_120a` GEMV/GEMM kernel + CUDA `cudaMemPool_t` / Green Context partition manager.
5. **Pair-LUT Scale Format:** `E8M0` vs. `E4M3` (with or without a per-tensor factor) for the `~4.25` bpw Pair-LUT mode. `E8M0` may be wrong here: at `~4` bpw, power-of-2 scale steps cost more than with 8-bit elements (NVFP4 uses `UE4M3` scales for `E2M1` elements for this reason). Measure with the `tests/benchmarks/codec_scale_survey/` method before locking.
6. **Scale-Factor Layout for the Hardware Path:** Row-major `scales[]` (register-level GEMV dequant) vs. CUTLASS's interleaved `Sm1xxBlockScaledBasicChunk` layout (`sm_120` `mxf8f6f4` block-scaled MMA), or both per partition, and whether `M` / `K_pad` must be padded further to that layout's atom (128 rows × 4 scale bytes).
