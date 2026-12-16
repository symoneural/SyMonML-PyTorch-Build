#!/usr/bin/env bash
# ==============================================================================
# scripts/run_role.sh — Launch one isolated Symon machine role:
#   thinclient : Stateless UI / web edge proxy (zero DB, zero GPU; points at Symon_Server)
#   server     : Stateful API, accounts, billing & storage (points at Symon_Engine)
#   engine     : GPU inference compute runtime (colocated today, dedicated rack later)
#
# Usage:
#   bash scripts/run_role.sh thinclient   # requires PORTAL_API_UPSTREAM (default http://127.0.0.1:9100)
#   bash scripts/run_role.sh server       # listens on API_HOST:9100; uses CPP_BASE_URL for Symon_Engine
#   bash scripts/run_role.sh engine       # listens on CPP_HOST:9200 (or custom SYMON_ENGINE_CMD)
# ==============================================================================
set -euo pipefail

ROLE="${1:-}"
STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

case "${ROLE}" in
    thinclient)
        export SYMON_ROLE="thinclient"
        export SYMON_LOCAL_TRANSPORT="http"
        export PORTAL_API_UPSTREAM="${PORTAL_API_UPSTREAM:-http://127.0.0.1:9100}"
        export PORTAL_MCP_UPSTREAM="${PORTAL_MCP_UPSTREAM:-http://127.0.0.1:9300}"
        echo "Starting Symon_ThinClient (stateless edge -> API=${PORTAL_API_UPSTREAM})"
        exec bash "${STACK_ROOT}/portal/run_portal.sh"
        ;;
    server)
        export SYMON_ROLE="server"
        export SYMON_LOCAL_TRANSPORT="${SYMON_LOCAL_TRANSPORT:-http}"
        export CPP_BASE_URL="${CPP_BASE_URL:-http://127.0.0.1:9200}"
        echo "Starting Symon_Server (API=${API_HOST:-127.0.0.1}:9100 -> Engine=${CPP_BASE_URL})"
        exec bash "${STACK_ROOT}/engine/api/run_api.sh"
        ;;
    engine)
        export SYMON_ROLE="engine"
        if [[ -n "${SYMON_ENGINE_CMD:-}" ]]; then
            echo "Starting Symon_Engine (custom provider: ${SYMON_ENGINE_CMD})"
            exec bash -c "${SYMON_ENGINE_CMD}"
        fi
        echo "Starting Symon_Engine (llama.cpp provider on ${CPP_HOST:-127.0.0.1}:9200)"
        exec bash "${STACK_ROOT}/engine/cpp/run_llama_server.sh"
        ;;
    *)
        echo "Usage: bash $0 {thinclient|server|engine}" >&2
        exit 2
        ;;
esac
