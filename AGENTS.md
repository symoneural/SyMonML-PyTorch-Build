# AGENTS.md — SyMoNeuRaL Organization Master Rulebook

Applies to the entire `symoneural` GitHub organization (all 34 repositories) and
local bare-metal workspace under `/home/google/Desktop/Antigravity-Projects/symoneural-org/`.

Every AI coding agent (Antigravity, Codex, Claude, or any other tool) and human
contributor MUST follow these non-negotiable rules before editing or running code.

---

## 1. Non-Negotiable Architecture Rules

### 1.0 Two-Node Bare-Metal Hardware Map (Private LAN)
- **Compute / Inference Node (`symon` — MSI, `192.168.0.138`):**
  - Arch Linux bare metal, NVIDIA GeForce RTX 5070 Ti (16 GiB VRAM, CUDA 13.5 sm_120a).
  - Runs `symon-stdio` (`llama.cpp` + `mtmd` vision), `symon-pulse` (`neural_qp_pipe.py` + `SvtAv1EncApp`), `KalshiLab` gateway (`192.168.0.138:8768`), and `symon-long-context-studio` (`192.168.0.138:5000`).
  - Default active `symon-pulse` model: `symon-qwen3.5-9b-uncensored-cyber-v3-Q8_0.gguf` + `mmproj` (~10.4 GiB used, ~5.4 GiB free VRAM for SVT-AV1).
- **Storage & Frontend Node (`symon-alien-archlinux` — Alienware Aurora R11, `192.168.0.151`):**
  - Arch Linux bare metal, passwordless multiplexed SSH alias `ssh symon-storage` (TCP port `22222`).
  - Canonical storage root: `/home/google/symon-storage/{models,raw-media,vod,iptv,live}`.
  - Runs bare-metal MinIO S3 (`192.168.0.151:9000` API / `192.168.0.151:9001` Console, LAN buckets) and unified Caddy web frontend (`Caddyfile.symoneural-web`) serving `KalshiLab`, `symon-long-context-studio`, `symon-stage`, `symon-iptv`, and `symon-cast` while proxying compute calls to MSI (`192.168.0.138`) over the LAN.
- **Inter-Node Data Plane:** Keyless `ssh symon-storage` binary `stdio` pipes (`stdin`/`stdout`) between `192.168.0.138` and `192.168.0.151` — zero S3 API keys and zero HTTP serialization overhead between our two boxes.
- **RavenCalc Beta Quantitative Engine (Zero-HTTP `stdio` & POSIX FIFO):**
  - Compiled C++ binary: `/home/google/Desktop/Antigravity-Projects/SyMonML-PyTorch-Build/engine/app/ravencalc/bin/raven-calc` (`-O3 -march=native`).
  - Unified `stdio` + FIFO wrapper: `/home/google/Desktop/Antigravity-Projects/SyMonML-PyTorch-Build/engine/app/ravencalc/raven_stdio.py` listening on `/tmp/symon-pipes/raven-ctl.fifo` (reply `/tmp/symon-pipes/raven-ctl.reply`).
  - Supported NDJSON ops across the org: `kalshi_price` & `wilson_lb` (`KalshiLab`), `pulse_qp` (`symon-pulse` QP/VMAF math), `studio_vram` (`symon-long-context-studio` & `symon-multi-model-workflow-studio` KV-cache/VRAM math), plus SymPy calculus ops (`differentiate`, `integrate`, `limit`, `series`, `solve`, `simplify`, `evaluate`).
- **Zero-HTTP RAG & Semantic Filter (`symon-filter`):**
  - Engine: `/home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/symon-filter/symon_filter.py` listening on `/tmp/symon-pipes/filter-ctl.fifo` (reply `/tmp/symon-pipes/filter-ctl.reply`), zero HTTP/TCP.
  - Index: MSI `/dev/shm/symon/rag-index/symon_rag.sqlite3` synced over keyless SSH `stdio` to Alienware `symon-storage:/home/google/symon-storage/rag-index/symon_rag.sqlite3` (RAM-pinned via `vmtouch`).
  - Pipelines: `filter_kalshi` (sub-50ms market + `RavenCalc` EV filter), `filter_video` (VOD scene complexity/QP recall), and `filter_code` (34-repo code & `AGENTS.md` RAG).
- **VRAM & Process Watchdog (`symon-model-mgr`):**
  - Engine: `/home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/symon_model_mgr.py` listening on `/tmp/symon-pipes/model-ctl.fifo` (reply `/tmp/symon-pipes/model-ctl.reply`).
  - FIFO Commands: `LOAD <model>`, `UNLOAD`, `SWAP <model>`, `ACQUIRE_VRAM <needed_mib> <job_id> [pid]`, `RELEASE_VRAM <job_id> [RESTORE_NOW]`, `WATCHDOG_STATUS`, `STATUS`, `SHUTDOWN`.
  - Guards the 16 GiB RTX 5070 Ti against OOM crashes during heavy `symon-pulse` encodes or studio jobs, reaps stale leases, recovers crashed workers, and automatically restores default `9b-uncensored` (`symon-qwen3.5-9b-uncensored-cyber-v3-Q8_0.gguf` + `mmproj`) when idle.
- **Architecture & 34-Repo Capability Manifest:**
  - See `ARCHITECTURE.md` for full As-Found -> As-Left transformations, two-node hardware wiring, and one-line start/stop/monitor/benchmark commands.
  - Live 34-repo registry: `/home/google/Desktop/Antigravity-Projects/symoneural-org/ecosystem_manifest.json` (served at `GET /studio/long-context/api/ecosystem`).

### 1.1 Bare-Metal Only (Zero Docker / Zero Containers)
- All SyMoNeuRaL workloads run directly on bare-metal Linux (Arch Linux, NVIDIA
  RTX 5070 Ti 16 GiB VRAM) behind our private firewall.
- NEVER create `docker-compose.yml`, Dockerfiles, or container wrappers.
- Use native Linux binaries, shared virtual environments (`/home/google/stacks/.venv-src`),
  POSIX named pipes (`/tmp/symon-pipes`), and shared memory (`/dev/shm/symon`).

### 1.2 Zero-HTTP Local Data Plane (`stdio` Binary Piping & `/dev/shm`)
- NEVER use HTTP, REST, FastAPI, or OpenAI-compatible web endpoints for local
  video frame transport, AI quantization/inference data transport, or local
  storage-to-encoder transfers behind our private firewall.
- All local machine-to-machine data between MinIO S3, FFmpeg, AI vision/quantization
  models, and SVT-AV1 MUST use zero-HTTP `stdio` binary piping (`stdin` / `stdout`
  via `sys.stdin.buffer` / `sys.stdout.buffer` or POSIX named pipes in
  `/tmp/symon-pipes`) or `/dev/shm/symon` shared memory.
- Reference zero-HTTP pipeline shape:
  `mc cat / rclone cat -> ffmpeg -f rawvideo - | symon-pulse stdio worker | SvtAv1EncApp -i stdin ...`
- For native C++ `llama.cpp` + `mtmd` multimodal vision inference, invoke
  `symon-stdio` (isolated FD 1 via `dup`, zero TCP sockets, zero HTTP ports).

### 1.3 Reuse Existing `symoneural` Stack (Zero Generic Placeholder Wrappers)
- NEVER write generic placeholder AI wrappers or stub model servers from scratch.
- Always reuse our verified local `symoneural` repositories and patterns:
  - **Studio, VRAM Fit, Shared PyTorch & S3 Sync:**
    `/home/google/Desktop/Antigravity-Projects/symon-long-context-studio` (branch
    `feat/symon-compute-launcher`) — `stack.sh`, `symon-compute.sh`, `fit.py`,
    `host.sh storage` (`~/.config/symon-stacks/storage.env` + `rclone`), and
    prebuilt PyTorch 2.17 CUDA 13.5 sm_120 wheels in `/home/google/stacks/.venv-src`.
  - **Quantization & Native Inference Engines:**
    `/home/google/stacks/symon-exllamav3` (`convert.py` EXL3 conversion & GPU runtime)
    and `symon-llama.cpp` + `/home/google/Desktop/Antigravity-Projects/SyMonML-PyTorch-Build/engine/cpp/`
    (`apply_symon_arch.py` for `general.architecture = "symon"`, `build_symon_stdio.sh`,
    and `symon_stdio.cpp`).
  - **Existing `stdio` Bridge & MinIO S3 Patterns:**
    `/home/google/Desktop/Antigravity-Projects/KalshiLab/linuxfrontend/model_bridge.py`
    (`StdioModelAdapter`), `SyMonML-PyTorch-Build/engine/api/stdio_server.py`, and
    `/home/google/Desktop/Antigravity-Projects/KalshiLab/linuxfrontend/s3_storage.py`
    (zero-dependency AWS SigV4 MinIO client).

### 1.4 Unified SyMoNeuRaL Auth, Caddy Routing, GPU Telemetry & Licensing
- **Strip Upstream Branding & Official Licensing:** Every web frontend and proxy
  (`symon-stage`, `symon-iptv`, `symon-cast`, studios, consoles) MUST strip
  upstream branding, ship the official `MIT License` (`Copyright (c) 2026 Symon
  SAYS LLC d/b/a Symoneural`) in root `LICENSE`, and preserve all original
  upstream MIT/BSD/Apache 2.0 notices verbatim in `THIRD_PARTY_NOTICES.md`.
- **Native SyMoNeuRaL Auth:** Reuse `/home/google/Desktop/Antigravity-Projects/KalshiLab/linuxfrontend/user_store.py`
  (PBKDF2-HMAC-SHA256 in `~/.config/symon/users.json`, mode `0600`, outside git).
  NEVER hijack frontend user login with external `github.com` redirects.
- **Unified Caddy Routing:** Follow `/home/google/Desktop/Antigravity-Projects/symoneural-org/Caddyfile.symoneural-web`
  and `KalshiLab/backend/caddy/Caddyfile.symoneural-kalshilab` (local Unix admin
  socket `/run/caddy/admin.sock`, HSTS, `flush_interval -1` unbuffered streaming,
  loopback `127.0.0.1` service binds behind our single SyMoNeuRaL gateway).
- **Live GPU VRAM Telemetry:** Reuse `/home/google/Desktop/Antigravity-Projects/KalshiLab/linuxfrontend/hardware_telemetry.py`
  (`nvidia-smi` live reads for VRAM MiB, utilization %, temperature C, power W,
  P-state). NEVER display synthetic or estimated hardware numbers.

---

## 2. Engineering Discipline, Security & Handover Rules

- **Secret & Credential Hygiene:** Never commit API keys, private `.pem` files,
  tokens, `~/.config/symon*` files, `.venv*`, `private/`, live trading ledgers,
  raw model weights, or generated logs into git. Audit `.gitignore` and staged
  diffs before every commit.
- **Folder & Branch Discipline:** Respect repository boundaries (for example,
  never modify `KalshiLab/bensoriginalcode/` without explicit owner approval, and
  never overwrite active feature branches like `feat/fastapi-stdio-s3-studio` or
  `feat/symon-compute-launcher`).
- **Coding Style & Tests:** Use 4-space indentation in Python, `snake_case` for
  functions/modules, `PascalCase` for classes, `UPPER_CASE` for constants, and
  `Decimal` or integer cents for money. Run focused unit tests (`unittest` /
  `pytest` / `bash -n`) before committing.
- **Commits & Handover:** Use short, clear commit subjects. Before ending or
  pausing a session, check `git status` and update repo handover notes in place
  so any next agent can resume cleanly without context loss.

---

## 3. Complete `symoneural` Organization Map (34 Repositories)

### Tier 1: Media, Streaming & Vision Suite (`symon-main`)
- `symon-pulse` (`https://github.com/symoneural/symon-pulse`) — Zero-HTTP `stdio` AI quantization, psycho-visual QP optimization & SVT-AV1 core encoder (`core-encoder/`, `neural-qp-pipe/`).
- `symon-iptv` (`https://github.com/symoneural/symon-iptv`) — Bare-metal IPTV channel engine, local MinIO S3 storage sync & adaptive VOD `stdio` AV1 pipeline.
- `symon-stage` (`https://github.com/symoneural/symon-stage`) — SyMoNeuRaL creator live streaming, OBS RTMP/SRT ingest, live chat & Live-to-VOD MinIO archiving.
- `symon-cast` (`https://github.com/symoneural/symon-cast`) — Ultra-low-latency WebRTC/SRT/HLS/RTSP bare-metal edge router & `/iptv-routing` M3U8 distribution.

### Tier 2: Studios, Web Consoles & Orchestration
- `KalshiLab` (`https://github.com/symoneural/KalshiLab`) — SyMoNeuRaL unified web gateway, native auth, RTX 5070 Ti telemetry, RavenCalc, MCP PKCE & KalshiLab trading desk (`bensoriginalcode/` isolated).
- `symon-long-context-studio` (`https://github.com/symoneural/symon-long-context-studio`) — Primary bare-metal model studio (branch `feat/symon-compute-launcher`), VRAM fit (`fit.py`), HF/MinIO S3 model sync & ExLlamaV3/PyTorch stack builder.
- `symon-multi-model-workflow-studio` (`https://github.com/symoneural/symon-multi-model-workflow-studio`) — Multi-model orchestration studio UI & pipeline coordinator.
- `symon-local-model-runner` (`https://github.com/symoneural/symon-local-model-runner`) — Bare-metal local model execution runner.
- `symon-model-training-studio` (`https://github.com/symoneural/symon-model-training-studio`) — Local fine-tuning, adapter training & dataset preparation studio.
- `symon-offline-multimodal-server` (`https://github.com/symoneural/symon-offline-multimodal-server`) — Offline vision/audio/text multimodal inference runtime.
- `symon-distributed-inference-cloud` (`https://github.com/symoneural/symon-distributed-inference-cloud`) — Multi-node private LAN/WireGuard distributed inference orchestration.
- `symon-agent-serving-api` (`https://github.com/symoneural/symon-agent-serving-api`) — Agent orchestration & serving layer for SyMoNeuRaL workflows.
- `symon-Multi-Model-Workflows` (`https://github.com/symoneural/symon-Multi-Model-Workflows`) — Multi-model workflow definitions and chained agent pipelines.

### Tier 3: Production Inference & NIM Stacks
- `symon-sglang-nim-stack` (`https://github.com/symoneural/symon-sglang-nim-stack`) — SGLang production inference stack.
- `symon-vllm-nim-stack` (`https://github.com/symoneural/symon-vllm-nim-stack`) — vLLM production inference stack.
- `symon-lmdeploy-stack` (`https://github.com/symoneural/symon-lmdeploy-stack`) — LMDeploy TurboMind/PyTorch inference stack.
- `symon-nim-deploy` (`https://github.com/symoneural/symon-nim-deploy`) — Bare-metal NIM deployment manifests & tooling.
- `symon-dynamo` (`https://github.com/symoneural/symon-dynamo`) — Disaggregated serving & KV-cache routing runtime.
- `symon-tabbyAPI` (`https://github.com/symoneural/symon-tabbyAPI`) — ExLlamaV3 inference host (rebranded model alias `symon`).
- `symon-lms` (`https://github.com/symoneural/symon-lms`) — Local model management CLI & registry utilities.

### Tier 4: Core Engines, Quantization & ML Runtimes
- `symon-vllm` (`https://github.com/symoneural/symon-vllm`) — High-throughput PagedAttention inference engine.
- `symon-vllm-gguf-plugin` (`https://github.com/symoneural/symon-vllm-gguf-plugin`) — GGUF loader plugin for `symon-vllm`.
- `symon-llmfit` (`https://github.com/symoneural/symon-llmfit`) — Rust hardware & VRAM model-fit calculator.
- `symon-sglang` (`https://github.com/symoneural/symon-sglang`) — Structured generation & RadixAttention runtime.
- `symon-LocalAI` (`https://github.com/symoneural/symon-LocalAI`) — Multi-backend local AI runtime.
- `symon-llama.cpp` (`https://github.com/symoneural/symon-llama.cpp`) — Core C++/CUDA GGUF quantization (`llama-quantize`) and `mtmd` vision engine.
- `symon-pytorch` (`https://github.com/symoneural/symon-pytorch`) — Source-built PyTorch CUDA 13.5 sm_120 (RTX 5070 Ti Blackwell) runtime.
- `symon-transformers` (`https://github.com/symoneural/symon-transformers`) — Model architectures, tokenizers & checkpoint conversion utilities.
- `symon-lmdeploy` (`https://github.com/symoneural/symon-lmdeploy`) — AWQ/FP8 quantization & TurboMind runtime.
- `symon-mlx` (`https://github.com/symoneural/symon-mlx`) — Apple Silicon array framework for partner/edge nodes.
- `symon-exllamav3` (`https://github.com/symoneural/symon-exllamav3`) — EXL3 quantization (`convert.py`) & Blackwell CUDA inference kernel library.
- `SyMonML-PyTorch-Build` (`https://github.com/symoneural/SyMonML-PyTorch-Build`) — Native C++ zero-HTTP `symon-stdio` engine, `apply_symon_arch.py` (`general.architecture = "symon"`), and SyMonML build suite.
- `symon-mlx-lm` (`https://github.com/symoneural/symon-mlx-lm`) — MLX language model conversion & local runner.
- `symon-ggml` (`https://github.com/symoneural/symon-ggml`) — Low-level tensor library underlying `symon-llama.cpp`.
