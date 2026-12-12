#!/usr/bin/env bash
# scripts/symon_app_factory.sh — Control wrapper for Symon Apple App Factory
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON_BIN="${STACK_ROOT}/.venv/bin/python"
[[ -x "${PYTHON_BIN}" ]] || PYTHON_BIN="python3"
exec "${PYTHON_BIN}" "${SCRIPT_DIR}/symon_app_factory.py" "$@"
