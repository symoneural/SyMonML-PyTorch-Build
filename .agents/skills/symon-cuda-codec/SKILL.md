---
name: symon-cuda-codec
description: >-
  Design, implement, compile, and verify custom Symon 1-byte FP8 E4M3 weight encoders,
  warp-friendly CUDA sm_120a decoders, and dedicated RTX 5070 Ti 15.92 GiB VRAM partitions
  (Encoder, LLM Decoder, Diffusers Decoder, Auxiliary/Tools) referencing pinned NVIDIA
  CUTLASS, CUDA Samples, CCCL, TransformerEngine, and bitsandbytes source trees.
license: SymonSaysLLC Proprietary License 1.0
---

# symon-cuda-codec

Use this skill when designing, writing, profiling, or verifying custom Symon quantization formats, CUDA `sm_120a` (`RTX 5070 Ti`, CUDA `13.4`) encoder/decoder kernels, warp-friendly memory layouts, or dedicated multi-partition VRAM arenas.

## Core Locked Design Invariants

Always reason strictly in **VRAM (`GiB` / `MiB` matching `nvidia-smi`)** — never confuse storage file sizes with GPU VRAM budgets.

1. **Hardware Target:** NVIDIA GeForce RTX 5070 Ti (`16,303 MiB` = `15.92 GiB` usable VRAM, Blackwell `sm_120a`, CUDA Toolkit `13.4`, 32-thread warps, 128-byte GDDR7 cache lines).
2. **Minimum Storage Unit:** **`1 byte` (`uint8_t`)** — no sub-byte bit-shifting unless explicitly requested for an optional compressed mode.
3. **Locked Block & Scale Spec:**
   - **Weight format:** `FP8 E4M3` (`1` sign + `4` exponent + `3` mantissa = `8` bits) for `1 weight/byte` components *(optional `1-byte` Pair-LUT `2 weights/byte` when fitting >11.5B LLM decoders alongside co-resident partitions)*.
   - **Block geometry:** **`1` high × `32` wide** horizontal blocks along the inner dot-product axis (`K`), rescaling once every 32 parameters.
   - **Scale format:** Symmetric **`FP8 E4M3`** (1 byte per 32 parameters, `+3.125%` VRAM), **not nested**.
   - **Memory placement:** **Separate parallel arrays** (`weights[]` + `scales[]`), 128-byte aligned for coalesced GDDR7 warp loads (never broken `33`/`34`-byte inline structs).
   - **Sparse outlier lane:** Strictly inside an individual weight matrix (never for component routing); default **dense** (`0%` extra VRAM), or optional 2-stage row-grouped `BF16` side-pass (`+1–2%` VRAM) so the main dense kernel remains branchless.
4. **4-Partition Co-Resident VRAM Budget (`15.92 GiB`):**
   - **Standalone Encoder:** `1.50 GiB` (`FP8 E4M3`, `1×32`, `~1.5B` params)
   - **LLM Decoder:** `7.50 GiB` (`1-byte` Pair-LUT for `14B`, or `1 weight/byte` up to `~7.7B`)
   - **Diffusers Decoder:** `3.50 GiB` (`FP8 E4M3` DiT/UNet + `BF16` VAE + latents)
   - **Auxiliary Driver** *(Tools/Router + `BF16` projectors + `FP8` 8k KV cache + shared handoff buffer + CUDA + Desktop)*: `3.42 GiB`
   - *Component mapping (`Encoder -> LLM / Diffusers / Tools`) lives in the **Shared Handoff Buffer + tiny `BF16` Projectors** — never in a sparse outlier lane.*

## Progressive References

Load only the reference file needed for the current step:
- Locked VRAM math, partition budgets, and CUDA `13.4` / `sm_120a` build & profile recipes: [references/symon-vram-spec.md](./references/symon-vram-spec.md)
- Curated file map and provenance pins for `/home/google/nvidia-refs/{cutlass,cuda-samples,cccl,TransformerEngine,bitsandbytes}`: [references/nvidia-upstream-map.md](./references/nvidia-upstream-map.md)

## Workflow

1. **Verify GPU & Pinned References First:**
   Run [scripts/verify_cuda_codec_env.sh](./scripts/verify_cuda_codec_env.sh) to confirm `nvcc 13.4`, RTX 5070 Ti `sm_120a`, live free VRAM, and clean upstream pins.
2. **Respect Existing Runtime Isolation:**
   Never run unpinned `unsloth` auto-install scripts over `/home/google/SymonStack/.venv` (`torch 2.15.0+cu132`, `bitsandbytes 0.51.0`, `peft 0.22.0`). Never evict or disturb live production `symonstack.service` (`Symon 27B`) during experiments without explicit approval.
3. **Design & Implement Against Official Primitives:**
   - Use **CUTLASS `87_blackwell_geforce_gemm_blockwise`** and **`79_blackwell_geforce_gemm`** as the primary `sm_120a` blockwise `FP8` / `CuTe` warp-layout reference.
   - Use **CUTLASS `95_blackwell_gemm_green_context`** and **`cuda-samples` `streamOrderedAllocation`** for isolated VRAM arenas / compute partitioning.
   - Use **CCCL CUB (`cub::WarpReduce`, `cub::WarpLoad`)** for `1 × 32` warp reductions and vectorized 128-bit (`uint4`) coalesced loads.
   - Use **TransformerEngine `fp8_blockwise` / `mxfp8`** and **`bitsandbytes` `csrc/kernels.cu`** as encoder/dequantizer reference implementations.
4. **Verify Numerics, VRAM, and Bandwidth:**
   - Check max-absolute error and cosine similarity against a `BF16` reference matrix.
   - Confirm peak allocated VRAM fits strictly within the assigned partition budget via `nvidia-smi` / `cudaMemGetInfo`.
   - Profile GDDR7 throughput and warp stall reasons with `ncu` / `nsys` targeting `sm_120a`.

## Verification Step

```bash
bash /home/google/SymonStack/.agents/skills/symon-cuda-codec/scripts/verify_cuda_codec_env.sh
```
