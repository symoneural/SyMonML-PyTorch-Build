# SyMoNeuRaL Machine-Local `stdio` vs `http` Architecture & Multi-SDK Benchmark

*Measured live on `symon` (Intel Core i9-10900KF · 94 GiB DDR4 · NVIDIA GeForce RTX 5070 Ti 16 GB · CUDA 13.2) at 2026-12-12T10:04:01Z.*

## 1. Transport Policy & Security Architecture
- **Machine-local rule (`stdio` default):** Portal ↔ Engine API (`stdio_server.py`), Engine API ↔ Symon-27B (`symon-stdio`), Engine API ↔ Symon MCP (`symon-mcp/stdio_server.py`), and Symon MCP hooks all communicate strictly over OS `stdin`/`stdout` pipes (`0` internal TCP ports).
- **Router boundary (`http`/`https`):** HTTP/HTTPS is permitted ONLY past the router boundary (Caddy `*:443/*:80` -> Portal `:8000` Waitress + router webhook relay `:9100`), or when an owner explicitly toggles the **`stdio <-> http` switch** (`PUT /api/admin/transport`) for transport benchmarking.

## 2. Layer 1 — C++ Symon 27B (`symon-stdio` Pipe vs `llama-server` HTTP)
- **Quality Equivalence:** `3/3 byte-identical deterministic outputs (temp=0.0)` (greedy deterministic sampling `temp=0.0`).

| Metric | `stdio` (`symon-stdio`) | `http` (`llama-server`) | Delta |
| --- | ---: | ---: | ---: |
| Model Load / Boot | `3.316 s` | `3.528 s` | `-0.212 s` |
| Mean TTFT | `200.74 ms` | `201.7 ms` | `-0.96 ms` |
| Mean Gen Speed | `49.38 tok/s` | `49.44 tok/s` | `-0.06 tok/s` |
| Mean Prompt Eval | `510.0 tok/s` | `507.5 tok/s` | `+2.5 tok/s` |
| Multimodal Vision (`symon-mark.png`) | `1190.31 ms` | `1166.94 ms` | `+23.37 ms` |
| Resident GPU VRAM | `14838 MiB` | `14838 MiB` | `0 TCP sockets in stdio` |

## 3. Layer 2 — Symon MCP (`tools/call generate_sigil` x 40)
| Transport | Mean (ms) | p50 (ms) | p95 (ms) | Throughput (req/s) |
| --- | ---: | ---: | ---: | ---: |
| `stdio` (`JSON-RPC 2.0 pipe`) | `0.071` | `0.052` | `0.202` | `14181.1` |
| `http` (`ThreadingHTTPServer :9395`) | `0.382` | `0.378` | `0.426` | `2617.5` |

## 4. 7-Runtime SDK Matrix (`GET /api/context/profile` x 40 warmed requests)
| Runtime / SDK | Transport | Mean (ms) | p50 (ms) | p95 (ms) | Throughput (req/s) | HTTP Status |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **cpp** | `stdio` | `0.768` | `0.762` | `0.914` | `1302.1` | `200` |
| **cpp** | `http` | `0.525` | `0.518` | `0.617` | `1904.8` | `200` |
| **rust** | `stdio` | `0.752` | `0.754` | `0.913` | `1329.8` | `200` |
| **rust** | `http` | `0.522` | `0.517` | `0.586` | `1915.7` | `200` |
| **go** | `stdio` | `0.698` | `0.682` | `0.881` | `1432.7` | `200` |
| **go** | `http` | `0.483` | `0.47` | `0.613` | `2070.4` | `200` |
| **swift** | `stdio` | `0.822` | `0.839` | `0.964` | `1216.5` | `200` |
| **swift** | `http` | `0.677` | `0.647` | `0.86` | `1477.1` | `200` |
| **wasm** | `stdio` | `0.917` | `0.902` | `1.13` | `1090.5` | `200` |
| **wasm** | `http` | `2.305` | `2.229` | `2.896` | `433.8` | `200` |
| **typescript** | `stdio` | `0.881` | `0.873` | `1.141` | `1135.1` | `200` |
| **typescript** | `http` | `2.055` | `2.084` | `2.602` | `486.6` | `200` |
| **python** | `stdio` | `0.82` | `0.824` | `0.991` | `1219.8` | `200` |
| **python** | `http` | `0.657` | `0.632` | `0.819` | `1523.1` | `200` |

## 5. 8-Worker Concurrent Burst (`80` parallel `/api/context/profile` requests)
| Transport | Wall Time (s) | Aggregate Req/s | Mean (ms) | p50 (ms) | p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `stdio` (`8 dedicated pipes`) | `0.016` | `5036.4` | `1.377` | `1.327` | `1.956` |
| `http` (`uvicorn :9195 pool`) | `0.046` | `1723.1` | `4.445` | `4.498` | `5.655` |

## 6. In-Process WebAssembly WASI Reactor (`symon_core.wasm` Shared Linear Memory)
- **Iterations:** `500` SSE delta frames decoded inside WASM linear memory -> **`21696` ops/sec** (`46.09 µs/op`).
