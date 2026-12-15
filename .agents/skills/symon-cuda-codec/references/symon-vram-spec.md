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
- **`FP8 E4M3`** (`1` sign + `4` exponent + `3` mantissa = `8` bits): Range `±448`, smooth mantissa steps, native Blackwell `sm_120a` Tensor Core support. **Primary weight & scale format.**
- **`FP8 E5M2`** (`1S + 5E + 2M`): Range `±57,344`, coarser steps; suited for backward-pass gradients.
- **`INT8`** (`-127..+127`): Uniform linear spacing; simpler integer math, weaker near-zero resolution than `E4M3`.
- **`E8M0`** (`0S + 8E + 0M`): Positive power-of-2 exponent only (`2^-127..2^127`); scale-only format (OCP microscaling).
- **`1-Byte Pair-LUT`**: `uint8_t` (`0..255`) indexes a 256-entry shared-memory codebook returning 2 weights (`float2`/`bf16x2`) with zero sub-byte bit-shifting (`4.25` effective bpw with `FP8` scale per 32 params).

### 2.2 Block, Scale, and Memory Layout
- **Block geometry:** `1` row high × `32` columns wide (horizontal along inner dot-product dimension `K`).
  - Example (`5,120 × 5,120` matrix): `5,120` blocks high × `160` blocks wide (`819,200` blocks).
  - Dot-product factoring:
    $$y_i = \sum_{b=0}^{K/32 - 1} \text{scale}_{i,b} \cdot \left(\sum_{j=0}^{31} q_{i,\,32b+j} \cdot x_{32b+j}\right)$$
  - Rescaling occurs **once every `32` elements** (whenever the scale boundary is crossed); partial sums accumulate in `FP32` / `INT32` registers (zero overflow risk).
- **Scale format:** Symmetric **`FP8 E4M3`** (`1` byte per `32` parameters = `+3.125%` VRAM; `8.25` effective bpw). **Not nested** (single-level scales only).
- **VRAM placement:** **Separate parallel arrays** (Structure of Arrays):
  - `uint8_t weights[M * K]` — 128-byte aligned (4 contiguous 32-byte blocks = 1 exact GDDR7 cache line).
  - `uint8_t scales[M * (K / 32)]` — 128-byte aligned parallel `FP8 E4M3` scale array.
- **Sparse outlier lane (weight-matrix internal only):**
  - Default: **None (100% dense)** for `1 weight/byte` `FP8 E4M3` layers.
  - Optional 2-stage layout (when needed): zero extracted extreme weights (`~0.25%`) inside `weights[]` so Pass 1 stays branchless, and accumulate row-grouped `(uint16_t col, __nv_bfloat16 val)` in a tiny Pass 2 (`+1–2%` VRAM).
  - *Never confuse with inter-component mapping:* routing from `Encoder` -> `LLM / Diffusers / Tools` uses the **Shared Handoff Buffer + tiny `BF16` Projectors**.

## 3. Co-Resident 4-Partition VRAM Ledger (`15.92 GiB`)

| Partition | Format & Block Spec | VRAM Budget | Capacity Notes |
| :--- | :--- | :---: | :--- |
| **1. Standalone Encoder** | `FP8 E4M3` (`1 weight/byte`), `1×32`, `FP8 E4M3` scale, dense, separate arrays | **`1.50 GiB`** | Holds `~1.5B` shared bidirectional/prefix encoder |
| **2. LLM Decoder** | `1-byte` Pair-LUT (`2 weights/byte`) or `FP8 E4M3` (`1 weight/byte`), `1×32`, `FP8` scale | **`7.50 GiB`** | Holds `14B` (`Qwen3-14B` = `7.31 GiB`) in Pair-LUT, or `~7.7B` in `1 weight/byte` |
| **3. Diffusers Decoder** | `FP8 E4M3` (`1 weight/byte`), `1×32`, `FP8` scale + `BF16` VAE | **`3.50 GiB`** | Holds `~2.6B` UNet/DiT + VAE + high-res latents |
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
