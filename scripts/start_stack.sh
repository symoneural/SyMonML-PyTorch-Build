#!/usr/bin/env bash
# ==============================================================================
# scripts/start_stack.sh — Launch SyMoNeuRaL Engine API (:9100), C++ (:9200),
# MCP Bridge (:9300), and Decoupled Portal (:8000) with clean Ctrl+C shutdown.
# ==============================================================================
set -euo pipefail

STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIDS=()

# Ensure host-only internal Bearer token exists so local/remote SYMON_REQUIRE_AUTH=1
# keeps bridges/mcp-outputs/symon-mcp authenticated to engine/api without user prompts.
INTERNAL_ENV="${HOME}/.config/symon/internal.env"
if [[ ! -f "${INTERNAL_ENV}" ]] || ! grep -q '^SYMON_ADMIN_TOKEN=' "${INTERNAL_ENV}" 2>/dev/null; then
    mkdir -p "${HOME}/.config/symon"
    umask 077
    TOK="$(python3 -c 'import secrets; print("symon_int_" + secrets.token_urlsafe(32))')"
    printf '# Internal host-only SymonStack service token\nSYMON_ADMIN_TOKEN=%s\n' "${TOK}" > "${INTERNAL_ENV}"
    chmod 600 "${INTERNAL_ENV}"
fi
if [[ -z "${SYMON_ADMIN_TOKEN:-}" ]] && [[ -r "${INTERNAL_ENV}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${INTERNAL_ENV}"
    set +a
fi
export SYMON_REQUIRE_AUTH="${SYMON_REQUIRE_AUTH:-1}"

cleanup() {
    echo ""
    echo "Stopping SyMoNeuRaL stack..."
    for pid in "${PIDS[@]}"; do
        kill "${pid}" 2>/dev/null || true
    done
    wait 2>/dev/null || true
    echo "All services stopped cleanly."
}
trap cleanup INT TERM EXIT

bash "${STACK_ROOT}/engine/api/run_api.sh" &
PIDS+=($!)

# Auto-launch native C++ llama-server (:9200) if built and a local GGUF exists.
# Default CPP_GPU_LAYERS=0 inside start_stack.sh so llama-server uses 0 MiB VRAM
# and never competes with full-VRAM 16 GB PyTorch training runs (override with CPP_GPU_LAYERS=999).
if [[ -x "${STACK_ROOT}/engine/cpp/build/bin/llama-server" ]] && \
   compgen -G "${STACK_ROOT}/training/symon-322m-instruct/deploy/exports/gguf/*.gguf" >/dev/null 2>&1; then
    CPP_GPU_LAYERS="${CPP_GPU_LAYERS:-0}" bash "${STACK_ROOT}/engine/cpp/run_llama_server.sh" &
    PIDS+=($!)
fi

bash "${STACK_ROOT}/bridges/mcp-outputs/symon-mcp/run_mcp_http.sh" &
PIDS+=($!)

bash "${STACK_ROOT}/portal/run_portal.sh" &
PIDS+=($!)

sleep 2
echo ""
echo "=========================================================================="
echo " SYMONSTACK RUNNING — Press Ctrl+C to stop all services cleanly"
echo "--------------------------------------------------------------------------"
echo "  Portal (Web UI) : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/portal/PORT")"
echo "  Engine API      : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/engine/api/PORT")/docs"
echo "  Engine C++      : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/engine/cpp/PORT")/health"
echo "  MCP Bridge HTTP : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/bridges/mcp-outputs/symon-mcp/PORT")/mcp"
echo "  MinIO Console   : http://127.0.0.1:9001"
echo "=========================================================================="
echo ""

wait
