# engine/cpp — Native C++ / llama.cpp GGUF inference

- **Live engine:** `build/bin/symon-stdio` (`symon_stdio.cpp`, built by `build_symon_stdio.sh` against the llama.cpp
  server sources). The engine API (`engine/api/hooks/cpp_stdio_client.py`) starts it on the first chat and talks to it
  over stdin/stdout as JSON lines. It opens **no TCP port**. Settings and how to check what is loaded:
  [docs/symon-27b.md](../../docs/symon-27b.md#4-what-is-live-and-how-to-check-it).
- **Optional HTTP mode, not used in production:** `llama-server` on port `9200` (the `PORT` file). The engine only
  uses it when `CPP_BASE_URL` is set to an `http(s)://` URL; it is unset on the live service.
- **Target GPU:** NVIDIA GeForce RTX 5070 Ti (`CMAKE_CUDA_ARCHITECTURES=120a-real`)

## Pinned llama.cpp source

llama.cpp has no LTS releases; upstream tags a build (`bNNNN`) on nearly every merge. We pin one tag and only move
on purpose, after the gate below.

| | |
| --- | --- |
| **Pinned tag** | `b13358` (commit `08c00f2be`, 2026-12-15), recorded in [`LLAMA_CPP_PIN`](LLAMA_CPP_PIN) |
| **Our local edits** | [`patches/symon-arch.patch`](patches/symon-arch.patch): 8 files, the `symon` architecture for first-party models. `apply_symon_arch.py` produces the same edits (checked byte for byte on a clean checkout of `8b8662c`; on `b13358` the patch applies cleanly and the script then changes nothing). Symon 27B itself uses upstream's `qwen35` support. |
| **Live engine today** | still built from `8b8662c` (= `b13081` minus one Metal-only commit) in `build/`, until the switch is approved |
| **Candidate** | `build-b13358/` (CUDA `120a-real`, same CMake flags as `build/`); `symon-stdio` built against it with no adapter changes |

Reproduce a pinned build without touching the live one:

```bash
git -C src/llama.cpp fetch --tags origin
git -C src/llama.cpp worktree add --detach "$PWD/src/llama.cpp-b13358" b13358
git -C src/llama.cpp-b13358 apply --binary "$PWD/patches/symon-arch.patch"
cmake -S src/llama.cpp-b13358 -B build-b13358 -G Ninja -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON \
      -DCMAKE_CUDA_ARCHITECTURES=120a-real -DGGML_NATIVE=ON -DBUILD_SHARED_LIBS=ON -DLLAMA_BUILD_SERVER=ON \
      -DLLAMA_BUILD_TOOLS=ON -DLLAMA_BUILD_EXAMPLES=ON -DLLAMA_BUILD_TESTS=OFF -DLLAMA_OPENSSL=ON
cmake --build build-b13358 -j 12
LLAMA_SRC="$PWD/src/llama.cpp-b13358" LLAMA_BUILD="$PWD/build-b13358" bash build_symon_stdio.sh
```

**Upgrade gate** (run before any switch): `.venv/bin/python scripts/verify_engine_build.py --bin build-<tag>/bin/symon-stdio`
loads Symon 27B on the CPU with the GPU hidden (safe while the site is live) and checks an exact answer, arithmetic and
identity. The GPU half (speed, VRAM, the four baseline prompts) runs only in an approved window with `--gpu`.
A binary must always run with its own build's libraries: the API puts `DEFAULT_LLAMA_LIB` (`build/bin`) first on
`LD_LIBRARY_PATH`, so a build is switched by swapping the whole `build/` folder, never the binary alone.

## Build llama.cpp (CMake)
This produces the libraries `symon-stdio` links against (`libllama`, `libggml*`, `libmtmd`, in `build/bin/`). The
`llama-server` binary it also builds is only needed for the optional HTTP mode.
```bash
git clone https://github.com/ggml-org/llama.cpp.git ~/SymonStack/engine/cpp/src/llama.cpp
cmake -S ~/SymonStack/engine/cpp/src/llama.cpp \
      -B ~/SymonStack/engine/cpp/build \
      -G Ninja \
      -DCMAKE_BUILD_TYPE=Release \
      -DGGML_CUDA=ON \
      -DCMAKE_CUDA_ARCHITECTURES=120a-real \
      -DLLAMA_BUILD_SERVER=ON \
      -DLLAMA_BUILD_TESTS=OFF
cmake --build ~/SymonStack/engine/cpp/build --target llama-server -j
```

## Build `symon-stdio` (the live engine)
```bash
bash ~/SymonStack/engine/cpp/build_symon_stdio.sh
```

## Optional: standalone HTTP server on :9200 (not the production path)
```bash
bash ~/SymonStack/engine/cpp/run_llama_server.sh /path/to/model.gguf
```
