# SyMoNeuRaL Two-Node Bare-Metal Architecture (`ARCHITECTURE.md`)

**License:** MIT License — Copyright (c) 2026 Symon SAYS LLC d/b/a Symoneural (see `LICENSE`; upstream open-source notices preserved verbatim in `THIRD_PARTY_NOTICES.md`).

---

## 1. Two-Node Bare-Metal Hardware Layout (Private LAN)

All workloads run **100% bare metal** on Arch Linux (zero Docker, zero containers). All local and inter-node data transfers between our two machines use **zero-HTTP** keyless multiplexed SSH `stdio` pipes (`stdin`/`stdout`), POSIX named pipes (`/tmp/symon-pipes/*.fifo`), and RAM-backed shared memory (`/dev/shm/symon`).

```text
+--------------------------------------------------+        Keyless Multiplexed SSH stdio (:22222)        +----------------------------------------------------+
|  MSI Compute / AI Engine  (symon)                | <==================================================> |  Alienware Aurora R11 Storage/Web (symon-alien)    |
|  IP: 192.168.0.138  |  RTX 5070 Ti (16,303 MiB)  |   ssh symon-storage  <-->  ssh symon-msi             |  IP: 192.168.0.151  |  94 GiB RAM (vmtouch pinned) |
|  CUDA 13.5 (sm_120a) | 64 MB TCP + BBR           |   Zero HTTP / Zero S3 Keys / 108.1 MiB/s wire-rate   |  64 MB TCP + BBR    |  /home/google/symon-storage  |
+--------------------------------------------------+                                                      +----------------------------------------------------+
|  - symon-stdio (C++ llama.cpp + mtmd vision)     |                                                      |  - Caddy Reverse Proxy (:80 / :443)                |
|  - symon-model-mgr + VRAM Watchdog (FIFO)        |                                                      |  - MinIO Object Storage (:9000 API / :9001 UI)     |
|  - symon-enc (custom SVT-AV1 ROI) & symon-dec    |                                                      |  - symon-ram-pin (33.7 GB models + RAG in RAM)     |
|  - RavenCalc Beta C++ Engine (FIFO)              |                                                      |  - symon-cast (:1935/:8554/:8890/:8888/:8889)      |
|  - symon-filter Zero-HTTP RAG (FIFO + /dev/shm)  |                                                      |  - symon-stage (:8080) & symon-iptv (:8090)        |
|  - KalshiLab FastAPI/Uvicorn Gateway (:8768)     |                                                      |  - symon-studio-web (:8082 Long-Context/Workflows) |
+--------------------------------------------------+                                                      +----------------------------------------------------+
```

---

## 2. As-Found -> As-Left Component Transformations

| Component / Repo | Upstream Base (As-Found) | SyMoNeuRaL Upgrade (As-Left) |
| :--- | :--- | :--- |
| **`symon-pulse`** (`core-encoder`, `neural-qp-pipe`) | Stock SVT-AV1 + manual FFmpeg CLI (no live vision QP, static CRF) | Compiled native **`symon-enc`** (AVX-512/AVX2 + live `--symon-roi-pipe` per-frame ROI/QP modulation) and NVDEC-accelerated **`symon-dec`** (`h264/hevc/vp9/av1/mpeg2_cuvid` + `bwdif_cuda`), driven by `neural_qp_pipe.py` + `symon-stdio` Qwen3.5-9B-Uncensored vision over zero-HTTP `stdio` pipes. |
| **`symon-model-mgr`** (`symon-pulse/scripts/symon_model_mgr.py`) | Manual CLI model load/unload with OOM risk on 16 GiB GPU | POSIX FIFO daemon (`/tmp/symon-pipes/model-ctl.fifo`) with `posix_fadvise` page-cache pre-warming, sub-2s hot swaps, and an automatic **VRAM & Process Watchdog** (`ACQUIRE_VRAM` / `RELEASE_VRAM`, OOM pre-emption, crash recovery, 4s idle auto-restore to `9b-uncensored`). |
| **`symon-filter`** (`symon-pulse/symon-filter/symon_filter.py`) | Unfiltered full-context prompting across studios & KalshiLab | Zero-HTTP POSIX FIFO RAG engine (`/tmp/symon-pipes/filter-ctl.fifo`) backed by SQLite FTS5 + BM25 in `/dev/shm/symon/rag-index/` mirrored to Alienware RAM; cuts prompt tokens by **94.0%** and TTFT by **86.5%** across Kalshi (`0.21–0.73 ms`), Video (`0.71–1.61 ms`), and 34-repo code (`9.14 ms`). |
| **`SyMonML-PyTorch-Build`** + **`symon-llama.cpp`** | Upstream `llama.cpp` HTTP server + Python-only math | Patched GGUF architecture (`general.architecture = "symon"` via `apply_symon_arch.py`), compiled zero-HTTP **`symon-stdio`** (CUDA 13.5 `sm_120a` + `libmtmd` vision), and compiled **`RavenCalc Beta`** (`-O3 -march=native` C++ binary + FIFO daemon on `/tmp/symon-pipes/raven-ctl.fifo`). |
| **`KalshiLab`** (`linuxfrontend/`, `backend/`) | Ben's Windows-only codebase (`bensoriginalcode/`, kept 100% untouched) | Isolated Linux FastAPI/Uvicorn gateway (`:8768`), native PBKDF2-SHA256 SyMoNeuRaL Auth, live RTX 5070 Ti telemetry, `RavenCalc Beta` C++ EV/Kelly pricing (**1,055–1,327 req/s** through Alienware Caddy), `symon-filter` integration, and MinIO artifact storage. |
| **`symon-stage`** | Upstream Owncast branding & standalone binary | Bare-metal SyMoNeuRaL Creator Studio (`/stage`, `127.0.0.1:8080`, `symon-stage.service`) wired to `symon-cast` RTMP/SRT ingest, SQLite live chat, and instant Live-to-VOD archiving to `/home/google/symon-storage/live`. |
| **`symon-iptv`** | Upstream Hovod branding & Docker-oriented layout | Bare-metal SyMoNeuRaL IPTV & VOD server (`/iptv`, `127.0.0.1:8090`, `symon-iptv.service`) serving live M3U8 playlists, HTTP 206 byte-range VOD playback from `/home/google/symon-storage/vod`, and `symon-filter` video metadata search. |
| **`symon-cast`** | Upstream MediaMTX branding | Compiled bare-metal `/usr/local/bin/symon-cast` (`v1.0.0-symon-cast`) + SyMoNeuRaL edge dashboard (`/cast`, `127.0.0.1:8880`) serving RTMP `:1935`, RTSP `:8554`, SRT `:8890`, HLS `:8888`, WebRTC `:8889`, and `/iptv-routing`. |
| **`symon-long-context-studio`** & **`symon-multi-model-workflow-studio`** | Local single-node CLI launchers | Unified Alienware web console (`symon-studio-web.service`, `/studio/long-context` & `/studio/workflows`) bridged via keyless `ssh symon-msi` to MSI GPU telemetry, one-click `9B`/`27B` hot-swapper, VRAM Watchdog monitor, 34-repo ecosystem registry, and chained workflows. |

---

## 3. One-Line Operations Runbook (Start, Stop, Monitor, Benchmark)

### MSI Compute Node (`192.168.0.138`)

```bash
# Start VRAM Watchdog & Model Hot-Swapper daemon (auto-loads 9b-uncensored)
python3 /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/symon_model_mgr.py daemon

# Start RavenCalc Beta C++ FIFO daemon
python3 /home/google/Desktop/Antigravity-Projects/SyMonML-PyTorch-Build/engine/app/ravencalc/raven_stdio.py daemon

# Start symon-filter Zero-HTTP RAG FIFO daemon
python3 /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/symon-filter/symon_filter.py daemon

# Start KalshiLab Linux FastAPI/Uvicorn Gateway (port 8768)
KALSHILAB_LINUX_HOST=0.0.0.0 bash /home/google/Desktop/Antigravity-Projects/KalshiLab/linuxfrontend/start_linux_kalshilab.sh

# Monitor live Watchdog, active model, VRAM leases & RTX 5070 Ti thermals
python3 /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/symon_model_mgr.py send WATCHDOG_STATUS

# Hot-swap models from CLI (9b-uncensored | 9b-official | 27b-abliterated)
python3 /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/symon_model_mgr.py send SWAP 27b-abliterated

# Stop symon-model-mgr cleanly (releases VRAM)
python3 /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/symon_model_mgr.py send SHUTDOWN

# Run two-node zero-HTTP AI vision-guided AV1 transcode (auto-leases VRAM)
bash /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/run_stdio_encode.sh symon-storage:/home/google/symon-storage/raw-media/test-suite/1080p60_h264.mp4 symon-storage:/home/google/symon-storage/vod/benchmarks/out_av1.mp4 1920 1080 60 8

# Benchmark warm/cold model hot-swap timings across all 3 quantized models
python3 /home/google/Desktop/Antigravity-Projects/symon-media-suite/symon-pulse/scripts/symon_model_mgr.py bench
```

### Alienware Aurora R11 Storage & Frontend Node (`192.168.0.151`)

```bash
# Check health of all 8 bare-metal Alienware systemd services
ssh symon-storage 'systemctl is-active caddy symon-minio symon-ram-pin symon-cast symon-cast-ui symon-stage symon-iptv symon-studio-web'

# Restart all Alienware web & media services
ssh symon-storage 'sudo systemctl restart caddy symon-minio symon-cast symon-cast-ui symon-stage symon-iptv symon-studio-web'

# Stop all Alienware web & media services
ssh symon-storage 'sudo systemctl stop caddy symon-stage symon-iptv symon-cast-ui symon-cast symon-studio-web'

# Verify 100% RAM-pinned model & RAG residency in Alienware 94 GiB RAM
ssh symon-storage 'vmtouch -v /home/google/symon-storage/models /home/google/symon-storage/rag-index'

# View latest A/B & final 4-pipeline audit reports
ssh symon-storage 'cat /home/google/symon-storage/vod/benchmarks/final_system_audit.md'
```
