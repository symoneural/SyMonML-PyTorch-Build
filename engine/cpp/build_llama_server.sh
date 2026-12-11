#!/usr/bin/env bash
# ==============================================================================
# build_llama_server.sh — Native CUDA (sm_120a / RTX 5070 Ti) llama-server Build
# ==============================================================================
# Clones ggml-org/llama.cpp into engine/cpp/src/llama.cpp (if not present) and
# builds native `llama-server` + `llama-quantize` via CMake + Ninja.
# ==============================================================================
set -euo pipefail

CPP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="${CPP_DIR}/src/llama.cpp"
BUILD_DIR="${CPP_DIR}/build"
CUDA_ARCH="${LLAMA_CUDA_ARCH:-120a-real}"

if [[ ! -d "${SRC_DIR}/.git" ]]; then
    echo "Cloning llama.cpp into ${SRC_DIR} ..."
    mkdir -p "${CPP_DIR}/src"
    git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "${SRC_DIR}"
fi

GEN_ARGS=()
if command -v ninja >/dev/null 2>&1; then
    GEN_ARGS=(-G Ninja)
fi

echo "Configuring llama.cpp (GGML_CUDA=ON, arch=${CUDA_ARCH})..."
echo "[build_llama_server] Registering native Symon architecture (symon) in llama.cpp..."
python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/apply_symon_arch.py" --llama-dir "${SRC_DIR}"

cmake -S "${SRC_DIR}" \
      -B "${BUILD_DIR}" \
      "${GEN_ARGS[@]}" \
      -DCMAKE_BUILD_TYPE=Release \
      -DGGML_CUDA=ON \
      -DCMAKE_CUDA_ARCHITECTURES="${CUDA_ARCH}" \
      -DLLAMA_BUILD_SERVER=ON \
      -DLLAMA_BUILD_TESTS=OFF

echo "Building llama-server & llama-quantize..."
cmake --build "${BUILD_DIR}" --target llama-server llama-quantize -j

echo ""
echo "Built binaries:"
ls -lh "${BUILD_DIR}/bin/llama-server" "${BUILD_DIR}/bin/llama-quantize"
echo "Launch on :$(tr -d '[:space:]' < "${CPP_DIR}/PORT") with:"
echo "  bash ${CPP_DIR}/run_llama_server.sh /path/to/model.gguf"
