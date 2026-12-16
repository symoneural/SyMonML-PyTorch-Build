#!/usr/bin/env bash
set -euo pipefail

CPP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${LLAMA_SRC:-${CPP_DIR}/src/llama.cpp}"   # override to build against another checkout
BLD="${LLAMA_BUILD:-${CPP_DIR}/build}"       # override to build into a side-by-side build folder
OUT="${BLD}/bin/symon-stdio"
CUDA_INC="${CUDA_HOME:-/usr/local/cuda}/include"
EXTRA_INC=()
if [[ -d "${CUDA_INC}" ]]; then
  EXTRA_INC+=(-I"${CUDA_INC}")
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
  "${BLD}/ui/apps/chat/libllama-ui.a" \
  "${BLD}/bin/libllama-common.so.1.1.1" \
  "${BLD}/common/libllama-common-base.a" \
  "${BLD}/bin/libmtmd.so.1.1.1" \
  "${BLD}/bin/libllama.so.1.1.1" \
  "${BLD}/bin/libggml.so.1.2.0" \
  "${BLD}/bin/libggml-cpu.so.1.2.0" \
  "${BLD}/bin/libggml-cuda.so.1.2.0" \
  "${BLD}/bin/libggml-base.so.1.2.0" \
  "${BLD}/vendor/hash/libvendor-hash.a" \
  -lssl -lcrypto -ldl \
  -Wl,-rpath,"${BLD}/bin" \
  -o "${OUT}"

echo "BUILT: ${OUT} ($(du -h "${OUT}" | cut -f1))"
