#!/usr/bin/env bash
set -euo pipefail

CPP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${LLAMA_SRC:-${CPP_DIR}/src/llama.cpp}"   # override to build against another checkout
BLD="${LLAMA_BUILD:-${CPP_DIR}/build}"       # override to build into a side-by-side build folder
OUT="${BLD}/bin/symon-stdio"
CUDA_INC="${CUDA_HOME:-/opt/cuda}/include"
EXTRA_INC=()
if [[ -d "${CUDA_INC}" ]]; then
  EXTRA_INC+=(-I"${CUDA_INC}")
fi

EXTRA_LIBS=()
if [[ -f "${BLD}/ui/apps/chat/libllama-ui.a" ]]; then
  EXTRA_LIBS+=("${BLD}/ui/apps/chat/libllama-ui.a")
fi
if [[ -f "${BLD}/common/libllama-common-base.a" ]]; then
  EXTRA_LIBS+=("${BLD}/common/libllama-common-base.a")
fi
if [[ -f "${BLD}/vendor/hash/libvendor-hash.a" ]]; then
  EXTRA_LIBS+=("${BLD}/vendor/hash/libvendor-hash.a")
fi

g++ -O3 -std=c++17 -pthread \
  "${EXTRA_INC[@]}" \
  -I"${SRC}/tools/server" \
  -I"${SRC}/tools/mtmd" \
  -I"${SRC}/common" \
  -I"${SRC}/include" \
  -I"${SRC}/ggml/include" \
  -I"${SRC}/vendor" \
  -I"${SRC}" \
  -I"${BLD}/tools/server" \
  "${CPP_DIR}/symon_stdio.cpp" \
  "${BLD}/tools/server/libserver-context.a" \
  "${BLD}/bin/libllama-common.so" \
  "${BLD}/bin/libmtmd.so" \
  "${BLD}/bin/libllama.so" \
  "${BLD}/bin/libggml.so" \
  "${BLD}/bin/libggml-cpu.so" \
  "${BLD}/bin/libggml-cuda.so" \
  "${BLD}/bin/libggml-base.so" \
  "${EXTRA_LIBS[@]}" \
  -lssl -lcrypto -ldl \
  -Wl,-rpath,"${BLD}/bin" \
  -o "${OUT}"

echo "BUILT: ${OUT} ($(du -h "${OUT}" | cut -f1))"
