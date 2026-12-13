# SyMoNeuRaL First-Party Multi-Runtime SDKs (`bridges/sdks/`)

Consolidated from empirical transport benchmarks (`docs/STDIO-VS-HTTP-BENCHMARK.md`, `tests/benchmarks/uds_hybrid_benchmark.json`): core production support focuses on **Rust**, **Python**, **TypeScript**, and native platform apps (**Swift 6.4 / Apple** & **Kotlin / Android TV**). Redundant C++20, Go, and WASI targets were retired after benchmark evaluation and remain recoverable from Git history (`c784901` / tag `pre-release-2026-12-12`).

## Core Supported SDKs

| Runtime | Directory | Transports | Test Command |
| :--- | :--- | :--- | :--- |
| **Rust** | `bridges/sdks/rs/` | `stdio` OS pipes + HTTP/1.1 (`0.522ms`) | `cargo test --release` in `bridges/sdks/rs` |
| **Python 3.13** | `bridges/sdks/python/` | `stdio` + hybrid `uds` (`0o600`) + `http` (`0.657ms`) | `python -m unittest bridges/sdks/python/test_python_sdk.py -v` |
| **TypeScript** | `bridges/sdks/ts/` | Node v24 native `--experimental-strip-types` (`2.055ms`) | `node --experimental-strip-types --test bridges/sdks/ts/tests/sdk.test.ts` |
| **Swift 6.4** | `portal/app/apple/SymonKit` & `bridges/sdks/swift/` | `Foundation.Process` pipes + `URLSession` (`0.677ms`) | `swift test --scratch-path /tmp/symonkit-build` |
