#!/usr/bin/env bash
# scripts/recover_minio_artifacts.sh — Non-destructive MinIO artifact verification & recovery CLI.
set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"

if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
    PY_BIN="${SYMON_PYTHON}"
elif [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    PY_BIN="${REPO_ROOT}/.venv/bin/python"
elif [[ -x "/home/google/SymonStack/.venv/bin/python" ]]; then
    PY_BIN="/home/google/SymonStack/.venv/bin/python"
else
    PY_BIN="$(command -v python3)"
fi

cd "${REPO_ROOT}"
exec env PYTHONPATH="${REPO_ROOT}" "${PY_BIN}" -m shared.storage.minio_recovery "$@"
