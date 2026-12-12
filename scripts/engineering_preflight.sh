#!/usr/bin/env bash
set -euo pipefail
STACK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${STACK_ROOT}/.venv/bin/python"
[[ -x "${PY}" ]] || PY="python3"
exec "${PY}" "${STACK_ROOT}/scripts/engineering_preflight.py" "$@"
