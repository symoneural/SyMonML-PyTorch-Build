#!/usr/bin/env bash
# ==============================================================================
# ports.sh — Instant Port & Liveness Dashboard for ~/SymonStack
# ==============================================================================
# Scans every app's root PORT file so you NEVER have to hunt for a port again.
# Usage: bash ~/SymonStack/scripts/ports.sh  (or: make ports)
# ==============================================================================
set -euo pipefail

STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

printf "====================================================================================\n"
printf " SYMONSTACK LIVE PORT MAP  (%s)\n" "${STACK_ROOT}"
printf "====================================================================================\n"
printf " %-32s %-10s %-7s %-8s %s\n" "APPLICATION" "ROLE" "PORT" "STATUS" "URL"
printf " ----------------------------------------------------------------------------------\n"

while IFS= read -r port_file; do
    app_dir="$(dirname "${port_file}")"
    rel_dir="${app_dir#${STACK_ROOT}/}"
    port="$(tr -d '[:space:]' < "${port_file}")"
    [[ -z "${port}" ]] && continue

    case "${rel_dir}" in
        portal*)  role="CLIENT" ;;
        bridges*) role="BRIDGE" ;;
        engine*)  role="SERVER" ;;
        *)        role="APP" ;;
    esac

    if python3 -c "import socket, sys; s=socket.socket(); s.settimeout(0.25); sys.exit(0 if s.connect_ex(('127.0.0.1', int(sys.argv[1])))==0 else 1)" "${port}" 2>/dev/null; then
        status="[UP]"
    else
        status="[DOWN]"
    fi

    url="http://127.0.0.1:${port}"
    [[ "${rel_dir}" == "bridges/mcp-outputs/symon-mcp" ]] && url="http://127.0.0.1:${port}/mcp (+ stdio)"
    [[ "${rel_dir}" == "engine/storage" ]] && url="http://127.0.0.1:${port} (UI :9001)"

    printf " %-32s %-10s %-7s %-8s %s\n" "${rel_dir}" "${role}" "${port}" "${status}" "${url}"
done < <(find "${STACK_ROOT}" -maxdepth 4 \( -name .venv -o -name training -o -name node_modules \) -prune -o -name 'PORT' -type f -print | sort)

printf "====================================================================================\n"
printf " Blocks: 80xx=Portal/UI (8080 IPTV) | 90xx=Storage | 91xx=FastAPI | 92xx=C++ | 93xx=MCP Bridges\n"
