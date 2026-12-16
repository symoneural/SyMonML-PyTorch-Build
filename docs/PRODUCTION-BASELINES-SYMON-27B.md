# Symon 27B — Production Performance, Reliability & Usage Baselines

**Recorded:** `2026-12-12T12:23:00Z` · Raw JSON artifact: [training/symon-27b/production_baseline.json](file:///home/google/SymonStack/training/symon-27b/production_baseline.json)  
**Serving Stack:** Caddy TLS (system service) -> Flask Portal (`127.0.0.1:8000`, `symonstack.service`) -> FastAPI engine API on the Unix socket `engine/api/data/symon-api.sock` (`0600`) -> `symon-stdio` over stdin/stdout (`Symon-27B-IQ4_XS.gguf`, fine-tuned from `Qwen/Qwen3.8-27B`, Apache-2.0) on `NVIDIA GeForce RTX 5070 Ti` (`16,303 MiB`). Live settings: [symon-27b.md §4](symon-27b.md#4-what-is-live-and-how-to-check-it).

> **2026-12-16 baseline (commit `462f6df`, four prompts sent through symoneural.com, reasoning `auto`):**
> tank (multi-part calculus): first token 16.2 s, total 33.0 s, 48.6 tok/s, `ravencalc_compute` ×1 ·
> Basel (Wikipedia + calculator): 17.6 s, 38.9 s, 44.5 tok/s, `wikipedia_search_articles` only ·
> polynomial code: 1.5 s, 14.7 s, 43.8 tok/s, no tools · Kalshi: not logged (legacy connector reply).
> Time to first token here includes tool selection and thinking, so it is not comparable to the `reasoning=off`
> direct TTFT below. The `p50 TTFT <= 0.30s` target in §3 is a single-stream, reasoning-off figure.

---

## 1. Live Inference & Visual Baselines (Measured End-to-End Over Portal HTTP)

| Workload | Requests | Availability | TTFT (`p50`) | Wall Latency (`p50` / max) | Throughput | Billing Weight |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Chat Direct (`reasoning=off`, SSE)** | `5` | `100%` (`5/5`) | `0.219s` (`0.227s` max) | `0.935s` (`1.014s` max) | **`49.27 tok/s`** | `1.0x` (`total_tokens`) |
| **Reasoning · Moderate** | `1` | `100%` | `0.665s` | `1.954s` | `49.16 tok/s` | `1.0x` |
| **Reasoning · High** | `1` | `100%` | `0.304s` | `6.437s` | `49.46 tok/s` | `1.0x` |
| **Reasoning · Ultra** | `1` | `100%` | `2.852s` | `5.652s` | `49.41 tok/s` | **`1.5x`** (`728 -> 1,092`) |
| **Open MCP (Grounded UTC Tool)** | `1` | `100%` | — | `3.042s` | — (`1` tool exec) | `1.0x` |
| **3 Concurrent Direct Users** | `3` parallel | `100%` (`3/3` HTTP 200) | — | `0.928s` median (`0.480s`–`1.232s`) | Shared queue OK | Atomic per user |
| **Image Gen (`SSD-1B`, `768px`, `8` steps)** | `1` | `100%` | — | `4.842s` wall (`4.53s` render) | CUDA swap + return | `500` tokens (`750` HD) |
| **Sigils Sticker (`512px`, `4` steps + matte)** | `1` | `100%` | — | `3.822s` wall (`3.66s` render) | Transparent PNG | `500` GPU (`25` CPU cutout) |
| **First-Party `/suggest` Feedback** | `1` | `100%` | — | `< 1s` | SQLite WAL inbox | **`0` tokens** |

---

## 2. Host & Resource Envelope During Baseline Capture

- **Host Memory (`free -m`, `96,355 MiB` total):** `10,210 MiB` -> `11,297 MiB` used (`~85 GiB` available headroom).
- **GPU Idle & Active Return (`nvidia-smi`):** Returns cleanly to `20 MiB / 16,303 MiB` (`41°C`, `4.4W` idle; `51°C` peak swap return during capture) because `symon-stdio` and `SSD-1B` cooperate cleanly via `gpu_changer`.
- **Commissioning Reference Gate ([commissioning_report.json](file:///home/google/SymonStack/training/symon-27b/commissioning_report.json)):** `12 / 12` code & tool-honesty benchmark pass, `49.52 tok/s` mean generation, `419.6 tok/s` prompt processing, `0.153s` stdio direct TTFT.

---

## 3. Promotion Criteria for Future Model Upgrades

Before swapping `Symon 27B` out of production, any candidate model or quantization must be benchmarked against the baseline (`training/symon-27b/production_baseline.json` via `training/symon-27b/benchmark_symon27b.py` and `tests/benchmarks/stress_test_commercial.py`) and satisfy:
1. **Direct TTFT & Throughput:** `p50 TTFT <= 0.30s` and sustained decode `>= 40 tok/s` on single-GPU serving without starving `SSD-1B` disc handoffs.
2. **Reasoning & Tool Fidelity:** `12/12` pass on [benchmark_symon27b.py](file:///home/google/SymonStack/training/symon-27b/benchmark_symon27b.py), verified Open MCP structured tool invocation, and accurate `Direct` / `Moderate` / `High` / `Ultra` separation.
3. **Concurrency & Billing Parity:** `100%` HTTP 200 under 3-user concurrent load and zero atomic reservation drift across partial streams and GPU swaps.
4. **Release Stability:** All `tests/test_*.py` suites (`27/27`), `training/test_all.py` (`11/11`), and `scripts/test-preflight.sh` (`23/23`) passing post-swap with `pre-release-*` rollback tag retained.
