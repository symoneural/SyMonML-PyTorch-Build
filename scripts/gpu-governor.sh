#!/usr/bin/env bash
# scripts/gpu-governor.sh — Named exclusive GPU card lock for SyMoNeuRaL surfaces.
set -euo pipefail

LOCK_DIR="${SYMON_GPU_GOVERNOR_LOCK_DIR:-/tmp/symon-gpu-governor.d}"
HOLDER_FILE="${LOCK_DIR}/holder"
PID_FILE="${LOCK_DIR}/pid"
OWNER_PID="${SYMONEURAL_OWNER_PID:-${PPID}}"

CMD="${1:-}"
SURFACE="${2:-}"
TIMEOUT="${3:-300}"

if [[ -z "${CMD}" || -z "${SURFACE}" ]]; then
    echo "Usage: gpu-governor.sh <acquire|release> <surface> [timeout_sec]" >&2
    exit 2
fi

if [[ "${CMD}" == "acquire" ]]; then
    deadline=$(( $(date +%s) + TIMEOUT ))
    while ! mkdir "${LOCK_DIR}" 2>/dev/null; do
        if [[ -f "${PID_FILE}" ]]; then
            old_pid="$(cat "${PID_FILE}" 2>/dev/null || true)"
            if [[ -n "${old_pid}" ]] && ! kill -0 "${old_pid}" 2>/dev/null; then
                rm -rf "${LOCK_DIR}" 2>/dev/null || true
                continue
            fi
        fi
        now="$(date +%s)"
        if (( now >= deadline )); then
            holder="$(cat "${HOLDER_FILE}" 2>/dev/null || echo 'unknown')"
            echo "GPU busy (held by ${holder})" >&2
            exit 1
        fi
        sleep 0.25
    done
    printf '%s\n' "${SURFACE}" > "${HOLDER_FILE}"
    printf '%s\n' "${OWNER_PID}" > "${PID_FILE}"
    exit 0
fi

if [[ "${CMD}" == "release" ]]; then
    if [[ -d "${LOCK_DIR}" ]]; then
        holder="$(cat "${HOLDER_FILE}" 2>/dev/null || true)"
        if [[ -z "${holder}" || "${holder}" == "${SURFACE}" ]]; then
            rm -rf "${LOCK_DIR}" 2>/dev/null || true
        else
            echo "Refusing release for '${SURFACE}'; held by '${holder}'" >&2
            exit 1
        fi
    fi
    exit 0
fi

echo "Unknown governor command: ${CMD}" >&2
exit 2
