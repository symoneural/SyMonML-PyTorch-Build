# engine/cpp — Native C++ / llama.cpp GGUF Inference Slot (Port 9200)

- **Role:** Headless high-speed C++ CUDA GGUF inference server (`llama-server`)
- **Port:** `9200` (defined in `PORT`)
- **Contract:** OpenAI-compatible HTTP at `http://127.0.0.1:9200/v1` + `GET /health`
- **Target GPU:** NVIDIA GeForce RTX 5070 Ti (`CMAKE_CUDA_ARCHITECTURES=120a-real`)

## Build `llama-server` natively on Linux (when ready to serve GGUF)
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

## Launch
```bash
bash ~/SymonStack/engine/cpp/run_llama_server.sh /path/to/model.gguf
```
