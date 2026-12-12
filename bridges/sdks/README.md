# SyMoNeuRaL First-Party Multi-Runtime SDKs (`bridges/sdks/`)

Consolidated from empirical transport benchmarks (`docs/STDIO-VS-HTTP-BENCHMARK.md`, `training/symon-27b/uds_hybrid_benchmark.json`): core production support focuses on **Rust**, **Python**, **TypeScript**, and native platform apps (**Swift 6.4 / Apple** & **Kotlin / Android TV**), eliminating duplicate C++, Go, and WASI SDK maintenance while preserving them intact under [`bridges/sdks/experimental/`](experimental/) for future R&D.

## Core Supported SDKs

| Runtime | Directory | Transports | Test Command |
| :--- | :--- | :--- | :--- |
| **Rust** | `bridges/sdks/rs/` | `stdio` OS pipes + HTTP/1.1 (`0.522ms`) | `cargo test --release` in `bridges/sdks/rs` |
| **Python 3.13** | `bridges/sdks/python/` | `stdio` + hybrid `uds` (`0o600`) + `http` (`0.657ms`) | `python -m unittest bridges/sdks/python/test_python_sdk.py -v` |
| **TypeScript** | `bridges/sdks/ts/` | Node v24 native `--experimental-strip-types` (`2.055ms`) | `node --experimental-strip-types --test bridges/sdks/ts/tests/sdk.test.ts` |
| **Swift 6.4** | `portal/app/apple/SymonKit` & `bridges/sdks/swift/` | `Foundation.Process` pipes + `URLSession` (`0.677ms`) | `swift test --scratch-path /tmp/symonkit-build` |

## Preserved Experimental Targets (`bridges/sdks/experimental/`)

| Runtime | Directory | Rationale |
| :--- | :--- | :--- |
| **Go 1.24** | `bridges/sdks/experimental/go/` | `0.483ms` benchmark parity; superseded in prod by Rust (`0.522ms`) to keep one zero-GC native target |
| **C++20** | `bridges/sdks/experimental/cpp/` | `0.525ms`; native runtime reserved for inference (`engine/cpp`) rather than client SDK surface |
| **WASI / WASM** | `bridges/sdks/experimental/wasm/` | `2.305ms` host overhead; Rust crate can target `wasm32` directly later without maintaining Go WASI wrappers |
