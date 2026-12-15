#!/usr/bin/env bash
# Launch symon_watchdog.py in an isolated systemd --user scope (or detached setsid)
# so neither symonstack.service restarts nor IDE/GUI logouts kill training.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
    PY_BIN="${SYMON_PYTHON}"
elif [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    PY_BIN="${REPO_ROOT}/.venv/bin/python"
elif [[ -x "/home/google/SymonStack/.venv/bin/python" ]]; then
    PY_BIN="/home/google/SymonStack/.venv/bin/python"
else
    PY_BIN="$(command -v python3)"
fi
WATCHDOG_PY="${REPO_ROOT}/scripts/symon_watchdog.py"
LOCK_FILE="${SYMON_WATCHDOG_LOCK_FILE:-${REPO_ROOT}/training/watchdog.pid}"
OUT_LOG="${SYMON_WATCHDOG_OUT_LOG:-${REPO_ROOT}/training/watchdog.console.log}"

mkdir -p "${REPO_ROOT}/training"

if [[ -f "${LOCK_FILE}" ]]; then
    OLD_PID="$(cat "${LOCK_FILE}" 2>/dev/null || true)"
    if [[ -n "${OLD_PID}" && "${OLD_PID}" =~ ^[0-9]+$ ]] && kill -0 "${OLD_PID}" 2>/dev/null; then
        echo "ERROR: symon_watchdog already running (PID=${OLD_PID}). Stop it before relaunching." >&2
        exit 1
    fi
fi

EXTRA_ARGS=""
for arg in "$@"; do
    EXTRA_ARGS+=" $(printf '%q' "${arg}")"
done

INHIBIT_PREFIX=""
if command -v systemd-inhibit >/dev/null 2>&1; then
    INHIBIT_PREFIX="systemd-inhibit --what=sleep:idle --who=SymonWatchdog --why=SymonOvernightTraining "
fi

UNIT_NAME="symon-watchdog-$(date -u +%Y%m%d-%H%M%S)"
if command -v systemd-run >/dev/null 2>&1 && systemctl --user is-active default.target >/dev/null 2>&1; then
    setsid -f systemd-run --user --scope --unit "${UNIT_NAME}" --description "Symon Training Watchdog" \
        bash -c "echo \$\$ > '${LOCK_FILE}' && exec ${INHIBIT_PREFIX}'${PY_BIN}' -u '${WATCHDOG_PY}'${EXTRA_ARGS}" \
        >"${OUT_LOG}" 2>&1 < /dev/null
    sleep 1
else
    nohup setsid bash -c "echo \$\$ > '${LOCK_FILE}' && exec ${INHIBIT_PREFIX}'${PY_BIN}' -u '${WATCHDOG_PY}'${EXTRA_ARGS}" \
        >"${OUT_LOG}" 2>&1 < /dev/null &
    sleep 1
fi

NEW_PID="$(cat "${LOCK_FILE}" 2>/dev/null || true)"
echo "Launched symon_watchdog (unit=${UNIT_NAME}, pid=${NEW_PID:-starting})"
echo "Status JSON : ${REPO_ROOT}/training/watchdog_status.json"
echo "Console Log : ${OUT_LOG}"
