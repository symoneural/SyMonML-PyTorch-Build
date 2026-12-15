#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
PY="${STACK_ROOT}/.venv/bin/python"
[[ -x "${PY}" ]] || PY="$(command -v python3)"
exec "${PY}" -u "${SCRIPT_DIR}/server.py"
