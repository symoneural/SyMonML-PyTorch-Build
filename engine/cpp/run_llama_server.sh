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
    MODELS_ROOT="${SYMON_MODELS_DIR:-}"
    if [[ -z "${MODELS_ROOT}" ]]; then
        if [[ -d "/var/lib/symon/models" ]]; then
            MODELS_ROOT="/var/lib/symon/models"
        else
            MODELS_ROOT="${HOME}/.cache/symon-preview-models"
        fi
    fi
    GGUF_DIR="${STACK_ROOT}/training/symon-322m-instruct/deploy/exports/gguf"
    for cand in \
        "${MODELS_ROOT}/Symon-27B-IQ4_XS.gguf" \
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
CTX_SIZE="${CPP_CTX_SIZE:-4096}"
PARALLEL="${CPP_PARALLEL:-4}"
FLASH_ATTN="${CPP_FLASH_ATTN:-auto}"
KV_CACHE_TYPE_K="${CPP_CACHE_TYPE_K:-f16}"
KV_CACHE_TYPE_V="${CPP_CACHE_TYPE_V:-f16}"

# Size host-RAM KV/prompt cache dynamically from MemAvailable (up to 32 GiB on 94 GiB systems)
if [[ -z "${CPP_CACHE_RAM_MB:-}" ]]; then
    MEM_AVAIL_KB="$(awk '/^MemAvailable:/ {print $2; exit}' /proc/meminfo 2>/dev/null || echo 0)"
    MEM_AVAIL_MB=$(( MEM_AVAIL_KB / 1024 ))
    if (( MEM_AVAIL_MB >= 24576 )); then
        CACHE_RAM_MB=$(( MEM_AVAIL_MB / 3 ))
        (( CACHE_RAM_MB > 32768 )) && CACHE_RAM_MB=32768
    else
        CACHE_RAM_MB=4096
    fi
else
    CACHE_RAM_MB="${CPP_CACHE_RAM_MB}"
fi

N_CORES="$(nproc 2>/dev/null || echo 8)"
DEFAULT_THREADS=$(( N_CORES > 2 ? N_CORES / 2 : N_CORES ))
(( DEFAULT_THREADS > 12 )) && DEFAULT_THREADS=12
THREADS="${CPP_THREADS:-${DEFAULT_THREADS}}"
THREADS_BATCH="${CPP_THREADS_BATCH:-$(( N_CORES > 4 ? (N_CORES * 3) / 4 : N_CORES ))}"

EXTRA_ARGS=(
    --cache-ram "${CACHE_RAM_MB}"
    --cache-type-k "${KV_CACHE_TYPE_K}"
    --cache-type-v "${KV_CACHE_TYPE_V}"
    --kv-unified
    --parallel "${PARALLEL}"
    --threads "${THREADS}"
    --threads-batch "${THREADS_BATCH}"
    --flash-attn "${FLASH_ATTN}"
)

# Force KV cache strictly onto host DDR4 RAM when running CPU-only or when requested
NO_KV_OFFLOAD="${CPP_NO_KV_OFFLOAD:-auto}"
if [[ "${NO_KV_OFFLOAD}" == "1" ]] || { [[ "${NO_KV_OFFLOAD}" == "auto" ]] && [[ "${GPU_LAYERS}" == "0" ]]; }; then
    EXTRA_ARGS+=(--no-kv-offload)
fi

# When running 100% on CPU/RAM (ngl=0), hide CUDA devices so llama-server uses 0 MiB GPU VRAM
if [[ "${GPU_LAYERS}" == "0" ]]; then
    export CUDA_VISIBLE_DEVICES=""
fi

# Lock model weights & active buffers in RAM when RLIMIT_MEMLOCK permits
MLOCK_MODE="${CPP_MLOCK:-auto}"
MEMLOCK_LIMIT="$(ulimit -l 2>/dev/null || echo 0)"
if [[ "${MLOCK_MODE}" == "1" ]] || { [[ "${MLOCK_MODE}" == "auto" ]] && { [[ "${MEMLOCK_LIMIT}" == "unlimited" ]] || { [[ "${MEMLOCK_LIMIT}" =~ ^[0-9]+$ ]] && (( MEMLOCK_LIMIT >= 2097152 )); }; }; }; then
    EXTRA_ARGS+=(--load-mode mmap+mlock)
fi

echo "Starting native C++ llama-server on http://${HOST}:${PORT} | model=${MODEL_GGUF} | ctx=${CTX_SIZE} | ngl=${GPU_LAYERS} | cache_ram=${CACHE_RAM_MB}MiB | threads=${THREADS}/${THREADS_BATCH} | parallel=${PARALLEL}"
exec "${LLAMA_BIN}" \
    --model "${MODEL_GGUF}" \
    --host "${HOST}" \
    --port "${PORT}" \
    --ctx-size "${CTX_SIZE}" \
    --n-gpu-layers "${GPU_LAYERS}" \
    "${EXTRA_ARGS[@]}"
