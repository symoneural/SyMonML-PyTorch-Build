# engine/cpp — Native C++ / llama.cpp GGUF inference

- **Live engine:** `build/bin/symon-stdio` (`symon_stdio.cpp`, built by `build_symon_stdio.sh` against the llama.cpp
  server sources). The engine API (`engine/api/hooks/cpp_stdio_client.py`) starts it on the first chat and talks to it
  over stdin/stdout as JSON lines. It opens **no TCP port**. Settings and how to check what is loaded:
  [docs/symon-27b.md](../../docs/symon-27b.md#4-what-is-live-and-how-to-check-it).
- **Optional HTTP mode, not used in production:** `llama-server` on port `9200` (the `PORT` file). The engine only
  uses it when `CPP_BASE_URL` is set to an `http(s)://` URL; it is unset on the live service.
- **Target GPU:** NVIDIA GeForce RTX 5070 Ti (`CMAKE_CUDA_ARCHITECTURES=120a-real`)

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
