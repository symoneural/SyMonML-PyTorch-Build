# NVIDIA Dynamo on SYMON — Architecture, Build & Verification Guide

Authoritative engineering guide for SymonStack's integration of **NVIDIA Dynamo**
(`https://github.com/ai-dynamo/dynamo`, `Apache-2.0`) on **SYMON**
(`NVIDIA GeForce RTX 5070 Ti 15.92 GiB / 16,303 MiB`, Blackwell `sm_120`, CUDA `13.4`, driver `615.71.10`).

---

## 1. Pinned Source, Build Artifacts & Governance Audits

- **Upstream source mirror (read-only, pristine):** `/home/google/nvidia-refs/dynamo`
- **Source pin:** `/home/google/nvidia-refs/_pins/dynamo.pin.json`
  - Commit: `29cacafd435f1ed02cc6b9a61ee04a9af6e72cdb` (`2026-12-16 18:15:36 UTC`)
  - Declared license: `Apache-2.0` (`LICENSE` MD5 `7b4dd80b17a20d63dcf6672dd34e22b0`)
  - Verified clean via `pin.py check`: `matches the pin in every recorded field`
- **Disk identity (verified via `whereami.py`):**
  - Host: `symon` (`16528b8b01044c3197f5b38bdc3e6a95`), device `/dev/nvme0n1p3`, ext4 UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`
- **Isolated build & runtime root (never touches `SymonStack/.venv` or live `symonstack.service`):**
  `/home/google/SymonBuilds/dynamo-build/`
  - `wheels/ai_dynamo_runtime-1.9.0-cp311-abi3-linux_x86_64.whl` (`95 MiB`, SHA-256 `c4fbccfa2a4a82263a19634b8e244a4152e19c46e8d649dd259457ee02d24b24`)
    - Built with Rust release profile + features: `kv-indexer,slot-tracker,select-service,mm-routing,nvtx` (+ default `custom-policy,custom-engine,jemalloc`)
  - `wheels/ai_dynamo-1.9.0-py3-none-any.whl` (`5.6 MiB`, SHA-256 `6c8e01d70d475942abd32e42fba2cd9fde1f92ff431e62cd22e367cf9a179f17`)
  - `wheels/gpu_memory_service-0.9.0-cp313-cp313-linux_x86_64.whl` (`224 KiB`, SHA-256 `da404533ae55063718918a9506c695782838715152b3b80e83fcbc4d218b7d50`)
- **License & linkage audits:**
  - `copyleft-trace` on `_core.abi3.so` & `_allocator_ext.cpython-313-x86_64-linux-gnu.so`: **0 strong copyleft ELF `NEEDED` dependencies** (`libc`, `libm`, `ld-linux` LGPL dynamic weak; `libstdc++`, `libgcc_s` GCC-exception exempt). Note: `zeromq-src` (statically linked inside `_core.abi3.so` for ZMQ event plane) is **MPL-2.0** (weak file-level copyleft, compatible with proprietary distribution provided unmodified libzmq source notice is retained; NVIDIA enforces license policy via `deny.toml`).
  - `placement-triage` on `engine/dynamo/`, `engine/api/hooks/dynamo_hook.py`, `scripts/dynamo_stack.py`: **`SymonSaysLLC Proprietary License` -> `SymonSayDistribute`**.

---

## 2. How Dynamo Maps to Symon's 4-Partition Blackwell Architecture

| Layer / Component | Symon Budget (`15.92 GiB`) | NVIDIA Dynamo Primitive | SymonStack Owner |
| :--- | :--- | :--- | :--- |
| **Standalone Encoder** | `1.50 GiB` (`1,536 MiB`) | `ModelInput.Text` + `ModelType.Embedding` (`skip_model_assets=True`) | [`engine/dynamo/encoder_worker.py`](../../engine/dynamo/encoder_worker.py) |
| **LLM Decoder** | `7.50 GiB` (`7,680 MiB`) | `ModelInput.Text` + `ModelType.Chat \| Completions` (wraps `symon-stdio`, future `engine/cuda/` MXFP8, or TRT-LLM/vLLM/SGLang) | [`engine/dynamo/symon_worker.py`](../../engine/dynamo/symon_worker.py) |
| **Diffusers Decoder** | `3.50 GiB` (`3,584 MiB`) | `ModelInput.Text` + `ModelType.Images` (wraps `engine/app/sigils/` SSD-1B or FastVideo/Diffusers) | [`engine/dynamo/diffusers_worker.py`](../../engine/dynamo/diffusers_worker.py) |
| **Auxiliary / Shared Handoff / KV** | `3.42 GiB` (`3,503 MiB`) | **GPU Memory Service (`gpu_memory_service`)** CUDA VMM (`2 MiB` physical pages, `AF_UNIX + SCM_RIGHTS` zero-copy FD sharing, VA-stable `unmap`/`remap`) | [`engine/dynamo/vram_partitions.py`](../../engine/dynamo/vram_partitions.py) |
| **Tools / Router / OpenAI Edge** | Host RAM | Compiled Rust `dynamo.frontend` (OpenAI HTTP/SSE, KV-cache router, session affinity, multimodal routing, NVTX) | [`scripts/dynamo_stack.py`](../../scripts/dynamo_stack.py), [`engine/api/hooks/dynamo_hook.py`](../../engine/api/hooks/dynamo_hook.py) |

### Single-Node Local Mode (Zero etcd, Zero NATS, Zero Kubernetes)
Dynamo v1.9.0 runs completely self-contained on SYMON using:
- `DYN_DISCOVERY_BACKEND=file` (local temp/runtime KV directory via `DYN_FILE_KV`)
- `DYN_REQUEST_PLANE=tcp`
- `DYN_EVENT_PLANE=zmq`
- `DYN_SYSTEM_PORT=-1` (opt-in metrics port only when desired)

---

## 3. Verified Live Measurements (2026-12-16)

1. **RTX 5070 Ti CUDA VMM Zero-Copy GMS Proof (`scripts/dynamo_stack.py smoke-gms`):**
   - `2 MiB` CUDA VMM granularity confirmed on `NVIDIA GeForce RTX 5070 Ti` (`driver 615.71.10`, `cuda-bindings 13.5.1`).
   - Allocated `4 MiB` RW -> H2D copy -> published metadata -> `commit()` -> RO reader imported same physical FD over `AF_UNIX SCM_RIGHTS` -> verified byte-exact SHA-256 -> `unmap_all_vas()` -> `remap_all_vas()` at identical VA (`0x10012400000`) -> re-verified SHA-256 in **`202.08 ms`**, 100% VRAM freed on exit.
   - Upstream NVIDIA GMS unit/server suite: **`24/24 passed`** (`3.48 s`).
2. **Full Isolated Rust Frontend + 3-Worker E2E Proof (`scripts/dynamo_stack.py smoke-e2e`):**
   - Booted compiled `dynamo.frontend` + `symon-27b` (LLM) + `symon-encoder-fp8` (Encoder) + `symon-diffusers-fp8` (Diffusers) on loopback `file` + `zmq`.
   - Verified `/health` (`200 ready`), `/v1/models` (all 3 models registered), streaming `/v1/chat/completions` (`8` SSE chunks), `/v1/embeddings` (`64`-dim L2-normalized), and `/v1/images/generations` (valid `10,195`-byte PNG) in **`549.5 ms`** total wall time.

---

## 4. Quick Commands

```bash
# 1. Inspect pin, wheels, venv readiness, and RTX 5070 Ti 4-partition budget
python3 scripts/dynamo_stack.py status

# 2. Run real-hardware CUDA VMM zero-copy GMS roundtrip (refuses if GPU >12 GiB used)
/home/google/SymonBuilds/dynamo-build/.venv/bin/python scripts/dynamo_stack.py smoke-gms

# 3. Boot isolated Rust Frontend + 3 workers and verify all OpenAI endpoints
python3 scripts/dynamo_stack.py smoke-e2e

# 4. Run persistent local dev stack on 127.0.0.1:18088 (echo/synthetic mode, zero GPU)
python3 scripts/dynamo_stack.py serve --port 18088

# 5. Rebuild all 3 wheels cleanly from pinned source (keeps /home/google/nvidia-refs/dynamo pristine)
bash scripts/build_dynamo.sh
```

---

## 5. Next Steps (Explicitly Gated on Garrett's Choice)

1. **Choose primary GPU backend inside Dynamo's isolated venv (when ready to benchmark on GPU):**
   - **Option A (`--llm-backend stdio`):** Immediate zero-extra-dependency bridge to live `Symon-27B-IQ4_XS.gguf` via existing `symon-stdio` (requires choosing a quiet window when live `symonstack.service` isn't holding the GPU).
   - **Option B (`ai-dynamo[trtllm]` or `ai-dynamo[vllm]` or `ai-dynamo[sglang]`):** NVIDIA's native Blackwell FP8/NVFP4 engine wheels inside `/home/google/SymonBuilds/dynamo-build/.venv` (note Dynamo `pyproject.toml` declares mutual exclusion between `trtllm`, `vllm`, and `sglang` — pick ONE backend extra per venv).
   - **Option C (First-party `engine/cuda/` MXFP8 `sm_120a`):** Plug `libsymon_cuda.so` directly behind `SymonDynamoChatHandler` for 100% first-party Blackwell inference + NVIDIA Dynamo Rust Frontend & GMS.
2. **Yocto (`meta-symon` beside `meta-tegra`):** Package `ai-dynamo-runtime` + `gpu-memory-service` + `engine/cuda` (`symon-engine-cuda_0.1.0.bb`) cleanly with verified `Apache-2.0` + `MPL-2.0` (libzmq) attribution notices.
