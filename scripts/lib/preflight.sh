#!/usr/bin/env bash
# scripts/lib/preflight.sh
#
# Reusable preflight checks for scripts/deploy-react-flask.sh and
# scripts/rollback-react-flask.sh. Dot-source this file, then call functions.
#
# Design: every function returns 0 on OK, 1 on FATAL. Echoes a one-line
# diagnostic on stdout for each check. Non-interactive.
#
# Overrides for testing (never used in production):
#   PREFLIGHT_PGREP        — command replacing `pgrep` (test harness)
#   PREFLIGHT_CGROUP_FILE  — file path replacing /proc/<pid>/cgroup (test harness)
# These exist so scripts/test-preflight.sh can inject mock state without needing
# root or touching a real training process.
#
# Safe-path invariant for the deploy: every file this script writes lives under
# one of: portal/ engine/api/ start_stack.sh .gitignore
# SymonTraining/ (the dirty-with-training paths) is NOT in that list, so the
# dirty training files are untouched by construction.

set -u

preflight::_pgrep() {
    if [[ -n "${PREFLIGHT_PGREP:-}" ]]; then
        "${PREFLIGHT_PGREP}" "$@"
    else
        pgrep "$@"
    fi
}

preflight::_cgroup_of() {
    local pid="$1"
    if [[ -n "${PREFLIGHT_CGROUP_FILE:-}" ]]; then
        cat "${PREFLIGHT_CGROUP_FILE}"
        return
    fi
    if [[ ! -r "/proc/${pid}/cgroup" ]]; then
        return 2
    fi
    cat "/proc/${pid}/cgroup"
}

# check_source_files WORKTREE_DIR LIVE_DIR
#   Confirm the files the deploy expects to copy are present on both sides.
check_source_files() {
    local wt="$1" live="$2"
    local f
    for f in portal/web/dist portal/flask_app.py; do
        if [[ ! -e "${wt}/${f}" ]]; then
            echo "FATAL: ${wt}/${f} missing (did the Vite build run?)"
            return 1
        fi
    done
    for f in portal/server.py start_stack.sh; do
        if [[ ! -e "${live}/${f}" ]]; then
            echo "FATAL: ${live}/${f} missing (wrong LIVE path?)"
            return 1
        fi
    done
    echo "   source files present (worktree build + live checkout)"
    return 0
}

# check_trainer_isolation TRAIN_PATTERN WEB_SERVICE_NAME
#   Refuse the restart if any process matching TRAIN_PATTERN lives inside
#   WEB_SERVICE_NAME's cgroup (systemd KillMode=control-group would reap it).
#   Also refuses if we can't read /proc/<pid>/cgroup for a found trainer:
#   isolation that can't be verified is treated as non-isolated.
#   Passes (vacuously) if no process matches TRAIN_PATTERN.
check_trainer_isolation() {
    local train_pattern="$1" web_service="$2"
    local pid cg rc
    pid=$(preflight::_pgrep -f "${train_pattern}" 2>/dev/null | head -1)
    if [[ -z "${pid}" ]]; then
        echo "   no process matching '${train_pattern}' is running — isolation check vacuous"
        return 0
    fi
    cg=$(preflight::_cgroup_of "${pid}")
    rc=$?
    if [[ ${rc} -ne 0 ]]; then
        echo "FATAL: cannot read cgroup for trainer PID ${pid} (rc=${rc})"
        echo "       trainer isolation cannot be verified; refusing restart"
        return 1
    fi
    if grep -qF -- "${web_service}" <<<"${cg}"; then
        echo "FATAL: trainer PID ${pid} shares '${web_service}' cgroup:"
        while IFS= read -r line; do
            echo "       | ${line}"
        done <<<"${cg}"
        echo "       restarting '${web_service}' would kill it (KillMode=control-group)."
        echo "       detach first: setsid nohup <training command> & ; disown"
        return 1
    fi
    local first_line
    first_line=$(head -1 <<<"${cg}")
    echo "   trainer PID ${pid} in cgroup '${first_line}' — detached from '${web_service}' ✓"
    return 0
}

# check_training_still_running TRAIN_PATTERN [BASELINE_PID]
#   Post-restart sanity: trainer is still running.
#   If BASELINE_PID is given, also assert it's the SAME process.
check_training_still_running() {
    local train_pattern="$1" baseline_pid="${2:-}"
    local now_pid
    now_pid=$(preflight::_pgrep -f "${train_pattern}" 2>/dev/null | head -1)
    if [[ -z "${now_pid}" ]]; then
        echo "WARN: no process matching '${train_pattern}' running after restart"
        return 1
    fi
    if [[ -n "${baseline_pid}" && "${now_pid}" != "${baseline_pid}" ]]; then
        echo "WARN: trainer PID changed (${baseline_pid} -> ${now_pid}) — was it restarted?"
        return 1
    fi
    echo "   trainer PID ${now_pid} is running"
    return 0
}

# If someone runs this file directly, run a self-check (no deployment).
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    echo "preflight.sh self-test:"
    check_trainer_isolation 'nonexistent-pattern-xyz' 'symonstack.service'
fi
