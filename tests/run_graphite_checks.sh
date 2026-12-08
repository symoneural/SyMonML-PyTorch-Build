#!/usr/bin/env bash
# Rerunnable SyMoNeuRaL graphite UI, reviewed-access, and stubbed wallet/402 checks.
# Uses temporary SQLite DBs and a zero-GPU stubbed streaming model; never touches
# live databases, Stripe, live wallets, or GPU training.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_ROOT}"

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "${PYTHON_BIN}" ]]; then
    if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
        PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
    elif [[ -x "${HOME}/SymonStack/.venv/bin/python" ]]; then
        PYTHON_BIN="${HOME}/SymonStack/.venv/bin/python"
    else
        PYTHON_BIN="python3"
    fi
fi

"${PYTHON_BIN}" -m py_compile \
    engine/api/app.py \
    engine/api/hooks/auth_hook.py \
    engine/api/hooks/billing_hook.py \
    engine/api/hooks/cpp_hook.py \
    tests/_stub_api_runner.py \
    tests/test_reviewed_route_access.py \
    tests/test_billing_and_metering.py \
    tests/test_graphite_browser_checks.py

"${PYTHON_BIN}" -m unittest discover -s tests -p "test_*.py" -v
