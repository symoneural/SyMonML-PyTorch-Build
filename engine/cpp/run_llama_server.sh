#!/usr/bin/env bash
# Launches native C++ llama-server on the port declared in engine/cpp/PORT (9200).
set -euo pipefail

CPP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${CPP_DIR}/../.." && pwd)"
PORT="$(tr -d '[:space:]' < "${CPP_DIR}/PORT")"
HOST="${CPP_HOST:-127.0.0.1}"
MODEL_GGUF="${1:-${SYMON_GGUF_MODEL:-}}"
LLAMA_BIN="${LLAMA_SERVER_BIN:-${CPP_DIR}/build/bin/llama-server}"

if [[ ! -x "${LLAMA_BIN}" ]]; then
    if command -v llama-server >/dev/null 2>&1; then
        LLAMA_BIN="$(command -v llama-server)"
    else
        echo "ERROR: llama-server binary not found at ${LLAMA_BIN}." >&2
        echo "Build instructions: see ${CPP_DIR}/README.md" >&2
        exit 1
    fi
fi

# Auto-discover best local exported GGUF if none was explicitly provided
if [[ -z "${MODEL_GGUF}" ]]; then
    GGUF_DIR="${STACK_ROOT}/SymonTraining/deploy/quant_serve_322m/exports/gguf"
    for cand in \
        "${GGUF_DIR}/sft_chat_322m_hf_q8_0.gguf" \
        "${GGUF_DIR}/fineweb_322m_hf_q8_0.gguf" \
        "${GGUF_DIR}/sft_chat_322m_hf_f16.gguf" \
        "${GGUF_DIR}/fineweb_322m_hf_f16.gguf"; do
        if [[ -f "${cand}" ]]; then
            MODEL_GGUF="${cand}"
            break
        fi
    done
    if [[ -z "${MODEL_GGUF}" && -d "${GGUF_DIR}" ]]; then
        MODEL_GGUF="$(find "${GGUF_DIR}" -maxdepth 2 -name '*.gguf' -type f | sort | head -n 1 || true)"
    fi
fi

if [[ -z "${MODEL_GGUF}" || ! -f "${MODEL_GGUF}" ]]; then
    echo "Usage: bash $0 /path/to/model.gguf" >&2
    exit 2
fi

GPU_LAYERS="${CPP_GPU_LAYERS:-999}"
CTX_SIZE="${CPP_CTX_SIZE:-1024}"

echo "Starting native C++ llama-server on http://${HOST}:${PORT} | model=${MODEL_GGUF} | ctx=${CTX_SIZE} | ngl=${GPU_LAYERS}"
exec "${LLAMA_BIN}" \
    --model "${MODEL_GGUF}" \
    --host "${HOST}" \
    --port "${PORT}" \
    --ctx-size "${CTX_SIZE}" \
    --n-gpu-layers "${GPU_LAYERS}"
