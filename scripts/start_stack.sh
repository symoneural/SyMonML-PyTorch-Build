#!/usr/bin/env bash
# ==============================================================================
# scripts/start_stack.sh — Launch SyMoNeuRaL Stack.
#
# Transport policy:
#   - stdio (default): "if it's local it's stdio period". Only Portal (:8000,
#     router boundary behind Caddy) + optional webhook-only router relay (:9100)
#     listen on loopback; ALL internal engine/api, engine/cpp (symon-stdio),
#     and symon-mcp IPC uses stdin/stdout OS pipes (ZERO :9200 / :9300 HTTP).
#   - http (switch): Starts HTTP Engine API (:9100), C++ llama-server (:9200),
#     MCP HTTP (:9300), and Portal (:8000) for dual-transport benchmarking.
# ==============================================================================
set -euo pipefail

STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIDS=()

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
GITHUB_OAUTH_ENV="${HOME}/.config/symon/github_oauth.env"
if [[ -z "${SYMON_GITHUB_OAUTH_CLIENT_ID:-}" ]] && [[ -r "${GITHUB_OAUTH_ENV}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${GITHUB_OAUTH_ENV}"
    set +a
fi
GOOGLE_OAUTH_ENV="${HOME}/.config/symon/google_oauth.env"
if [[ -z "${SYMON_GOOGLE_OAUTH_CLIENT_ID:-}" ]] && [[ -r "${GOOGLE_OAUTH_ENV}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${GOOGLE_OAUTH_ENV}"
    set +a
fi
MAIL_ENV="${HOME}/.config/symon/mail.env"
if [[ -z "${SYMON_RESEND_API_KEY:-}" ]] && [[ -z "${SYMON_SMTP_HOST:-}" ]] && [[ -r "${MAIL_ENV}" ]]; then
    set -a
    # shellcheck disable=SC1090
    source "${MAIL_ENV}"
    set +a
fi
export SYMON_REQUIRE_AUTH="${SYMON_REQUIRE_AUTH:-1}"

PY="${STACK_ROOT}/.venv/bin/python"
[[ -x "${PY}" ]] || PY="$(command -v python3)"

LOCAL_TRANSPORT="$("${PY}" - <<PYEOF
import sys
sys.path.insert(0, "${STACK_ROOT}")
from engine.api.hooks.transport_switch import get_local_transport
print(get_local_transport())
PYEOF
)"
export SYMON_LOCAL_TRANSPORT="${SYMON_LOCAL_TRANSPORT:-${LOCAL_TRANSPORT}}"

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

if [[ "${SYMON_LOCAL_TRANSPORT}" == "http" ]]; then
    bash "${STACK_ROOT}/engine/api/run_api.sh" &
    PIDS+=($!)

    if [[ -x "${STACK_ROOT}/engine/cpp/build/bin/llama-server" ]] && \
       { [[ -n "${SYMON_GGUF_MODEL:-}" && -f "${SYMON_GGUF_MODEL:-}" ]] || \
         [[ -f "/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf" ]] || \
         compgen -G "${STACK_ROOT}/training/symon-322m-instruct/deploy/exports/gguf/*.gguf" >/dev/null 2>&1; }; then
        CPP_GPU_LAYERS="${CPP_GPU_LAYERS:-999}" bash "${STACK_ROOT}/engine/cpp/run_llama_server.sh" &
        PIDS+=($!)
    fi

    bash "${STACK_ROOT}/bridges/mcp-outputs/symon-mcp/run_mcp_http.sh" &
    PIDS+=($!)
else
    # Pure stdio mode: keep router-boundary Stripe webhook relay on :9100 ONLY if
    # SYMON_ENABLE_WEBHOOK_EDGE=1 (default 1 so Caddy /api/billing/webhook never 502s).
    # All non-webhook paths on :9100 return 403 ("use stdio"); :9200 and :9300 stay closed.
    if [[ "${SYMON_ENABLE_WEBHOOK_EDGE:-1}" == "1" ]]; then
        "${PY}" -u "${STACK_ROOT}/engine/api/webhook_edge.py" &
        PIDS+=($!)
    fi
fi

bash "${STACK_ROOT}/portal/run_portal.sh" &
PIDS+=($!)

sleep 2
echo ""
echo "=========================================================================="
echo " SYMONSTACK RUNNING (local_transport=${SYMON_LOCAL_TRANSPORT})"
echo "--------------------------------------------------------------------------"
echo "  Router Ingress  : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/portal/PORT") (Caddy edge)"
if [[ "${SYMON_LOCAL_TRANSPORT}" == "http" ]]; then
    echo "  Engine API HTTP : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/engine/api/PORT")/docs"
    echo "  Engine C++ HTTP : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/engine/cpp/PORT")/health"
    echo "  MCP Bridge HTTP : http://127.0.0.1:$(tr -d '[:space:]' < "${STACK_ROOT}/bridges/mcp-outputs/symon-mcp/PORT")/mcp"
else
    echo "  Engine API      : stdio (engine/api/stdio_server.py)"
    echo "  Engine C++      : stdio (engine/cpp/build/bin/symon-stdio)"
    echo "  MCP Bridge      : stdio (bridges/mcp-outputs/symon-mcp/stdio_server.py)"
fi
echo "  MinIO Console   : http://127.0.0.1:9001"
echo "=========================================================================="
echo ""

wait
