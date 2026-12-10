#!/usr/bin/env bash
# scripts/lib/preflight.sh
#
# Reusable preflight checks for scripts/deploy-react-flask.sh and
# scripts/rollback-react-flask.sh. Dot-source this file, then call functions.
#
# Design: every top-level function returns 0 on OK, 1 on FATAL. Each echoes
# diagnostic lines on stdout. Non-interactive.
#
# Distinct failure signals the caller needs (printed as the first word of
# the log line so machine-readable too):
#   OK                — clean and safe
#   REFUSE            — cgroup match / unreadable / unverifiable isolation
#   LOOKUP_FAIL       — pgrep errored (not "no match" — that's vacuous OK)
#   TRAINER_LOST     — an expected baseline PID is gone after restart
#
# Overrides for testing (never used in production):
#   PREFLIGHT_PGREP        — command replacing `pgrep` (test harness)
#   PREFLIGHT_CGROUP_FILE  — file path replacing /proc/<pid>/cgroup (test harness)
#   PREFLIGHT_CGROUP_MAP   — "pid:file,pid:file,..." override for per-PID
#                            cgroup lookups (used when a test needs several
#                            trainers with different cgroup strings)
#
# Safe-path invariant for the deploy: every file the deploy writes lives
# under one of: portal/, engine/api/, start_stack.sh, .gitignore.
# training/ is not in that list, so training files are untouched by
# construction.

set -u

preflight::_pgrep() {
    if [[ -n "${PREFLIGHT_PGREP:-}" ]]; then
        "${PREFLIGHT_PGREP}" "$@"
    else
        pgrep "$@"
    fi
}

# preflight::_cgroup_of PID
#   stdout: the cgroup string for PID (one line in cgroup v2, several in v1)
#   rc:  0 = read ok
#        2 = cannot read /proc/<pid>/cgroup (unverifiable)
preflight::_cgroup_of() {
    local pid="$1"
    # Per-PID map override takes precedence (test harness with multiple PIDs)
    if [[ -n "${PREFLIGHT_CGROUP_MAP:-}" ]]; then
        local entry
        IFS=',' read -r -a entries <<<"${PREFLIGHT_CGROUP_MAP}"
        for entry in "${entries[@]}"; do
            local k="${entry%%:*}" v="${entry#*:}"
            if [[ "${k}" == "${pid}" ]]; then
                if [[ ! -r "${v}" ]]; then
                    return 2
                fi
                cat "${v}"
                return 0
            fi
        done
        # No mapping for this PID → treat as unreadable
        return 2
    fi
    if [[ -n "${PREFLIGHT_CGROUP_FILE:-}" ]]; then
        if [[ ! -r "${PREFLIGHT_CGROUP_FILE}" ]]; then
            return 2
        fi
        cat "${PREFLIGHT_CGROUP_FILE}"
        return 0
    fi
    if [[ ! -r "/proc/${pid}/cgroup" ]]; then
        return 2
    fi
    cat "/proc/${pid}/cgroup"
}

# discover_trainer_pids TRAIN_PATTERN
#   stdout: PIDs, one per line (empty if no match)
#   rc:  0 = one or more matches
#        2 = no match ("confirmed no-training run" — vacuous OK)
#        3 = pgrep lookup failure (NOT a no-match)
# Note: real pgrep exits 1 on no match. We fold exit 1 into rc=2. Any other
# non-zero exit (including 2, 3, or 127 for a missing binary) is rc=3.
discover_trainer_pids() {
    local train_pattern="$1" out rc
    out=$(preflight::_pgrep -f "${train_pattern}" 2>/dev/null)
    rc=$?
    if [[ ${rc} -eq 0 ]]; then
        printf '%s\n' "${out}" | awk 'NF {print $1}'
        return 0
    elif [[ ${rc} -eq 1 ]]; then
        return 2
    else
        return 3
    fi
}

# assert_cgroup_safe_for_pid PID WEB_SERVICE
#   rc: 0 if PID's cgroup string does NOT contain WEB_SERVICE
#       1 if it DOES (unsafe), or if cgroup cannot be read.
assert_cgroup_safe_for_pid() {
    local pid="$1" web_service="$2" cg rc
    cg=$(preflight::_cgroup_of "${pid}")
    rc=$?
    if [[ ${rc} -ne 0 ]]; then
        echo "REFUSE PID ${pid}: cannot read cgroup (rc=${rc}); isolation unverifiable"
        return 1
    fi
    if grep -qF -- "${web_service}" <<<"${cg}"; then
        echo "REFUSE PID ${pid}: shares '${web_service}' cgroup:"
        while IFS= read -r line; do
            echo "       | ${line}"
        done <<<"${cg}"
        return 1
    fi
    local first_line
    first_line=$(head -1 <<<"${cg}")
    echo "OK PID ${pid}: cgroup '${first_line}' — detached from '${web_service}'"
    return 0
}

# check_trainer_isolation TRAIN_PATTERN WEB_SERVICE_NAME
#   Discover every matching trainer PID (not just the first). Refuse if ANY
#   is in the web service's cgroup, or if ANY cgroup is unreadable, or if
#   the pgrep lookup itself failed (distinct from no-match).
#   Returns 0 on all-clear or on confirmed no-training. 1 on any refusal.
#   Echoes a one-line "DISCOVERED N pids" summary on OK paths so the deploy
#   log distinguishes "0 matches" from "N matches, all safe".
check_trainer_isolation() {
    local train_pattern="$1" web_service="$2"
    local pids disc_rc any_refuse=0
    pids=$(discover_trainer_pids "${train_pattern}")
    disc_rc=$?
    if [[ ${disc_rc} -eq 2 ]]; then
        echo "OK DISCOVERED 0 pids matching '${train_pattern}' — confirmed no-training run (vacuous)"
        return 0
    elif [[ ${disc_rc} -eq 3 ]]; then
        echo "REFUSE LOOKUP_FAIL: pgrep errored looking up '${train_pattern}'"
        echo "       refusing restart: whether a trainer is running cannot be decided"
        return 1
    fi
    local n
    n=$(printf '%s\n' "${pids}" | awk 'NF' | wc -l)
    echo "   DISCOVERED ${n} pid(s) matching '${train_pattern}': $(printf '%s ' ${pids})"
    local pid
    while IFS= read -r pid; do
        [[ -z "${pid}" ]] && continue
        if ! assert_cgroup_safe_for_pid "${pid}" "${web_service}"; then
            any_refuse=1
        fi
    done <<<"${pids}"
    if [[ ${any_refuse} -ne 0 ]]; then
        echo "REFUSE: at least one trainer is unsafe; refusing restart of '${web_service}'"
        echo "       detach first: setsid nohup <training command> & ; disown"
        return 1
    fi
    echo "OK all ${n} trainer pid(s) are detached from '${web_service}'"
    return 0
}

# check_expected_trainers_alive PID [PID ...]
#   Called AFTER a restart with the baseline PIDs captured BEFORE the restart.
#   Returns 0 if every baseline PID is still a running process (kill -0).
#   Returns 1 with TRAINER_LOST signal otherwise.
#   PREFLIGHT_KILL0 overrides the alive check for tests.
check_expected_trainers_alive() {
    local -a baseline=("$@")
    if [[ ${#baseline[@]} -eq 0 ]]; then
        echo "OK no baseline trainer pids were recorded — nothing to confirm alive"
        return 0
    fi
    local pid lost=()
    for pid in "${baseline[@]}"; do
        local alive=0
        if [[ -n "${PREFLIGHT_KILL0:-}" ]]; then
            "${PREFLIGHT_KILL0}" "${pid}" && alive=1
        else
            kill -0 "${pid}" 2>/dev/null && alive=1
        fi
        if [[ ${alive} -ne 1 ]]; then
            lost+=("${pid}")
        fi
    done
    if [[ ${#lost[@]} -gt 0 ]]; then
        echo "FAIL TRAINER_LOST: expected trainer pid(s) no longer exist: ${lost[*]}"
        echo "       the restart reaped a trainer it was supposed to leave alone"
        echo "       deploy MUST NOT report success; roll back and investigate"
        return 1
    fi
    echo "OK every expected baseline trainer pid is still alive: ${baseline[*]}"
    return 0
}

# verify_trainers_unchanged_or_fail TRAIN_PATTERN WEB_SERVICE BASELINE_PIDS_SPACE_SEPARATED
#   Fail-closed check called IMMEDIATELY BEFORE a restart (deploy or rollback).
#   Discovers trainers right now and compares them to the baseline captured at
#   the top of the script. Refuses if:
#     * pgrep discovery itself fails (LOOKUP_FAIL)
#     * any baseline pid is no longer in the current list (TRAINER_LOST)
#     * any current pid (baseline or newly-appeared) lives in the web service's
#       cgroup (ANY_UNSAFE)
#     * any current pid's cgroup file is unreadable (UNVERIFIABLE)
#   This catches the exact case where a trainer appeared AFTER the initial
#   check (e.g. someone kicked off training between the preflight and the
#   restart) and would be reaped by the service restart.
verify_trainers_unchanged_or_fail() {
    local train_pattern="$1" web_service="$2" baseline_str="${3:-}"
    local -a baseline=()
    if [[ -n "${baseline_str}" ]]; then
        read -r -a baseline <<<"${baseline_str}"
    fi

    local current disc_rc
    current=$(discover_trainer_pids "${train_pattern}")
    disc_rc=$?
    if [[ ${disc_rc} -eq 3 ]]; then
        echo "REFUSE LOOKUP_FAIL (pre-restart recheck): pgrep errored looking up '${train_pattern}'"
        echo "       cannot decide whether trainers moved; fail-closed"
        return 1
    fi
    local -a current_arr=()
    if [[ ${disc_rc} -eq 0 ]]; then
        local p
        while IFS= read -r p; do
            [[ -n "${p}" ]] && current_arr+=("${p}")
        done <<<"${current}"
    fi

    # Any baseline pid that is no longer in current → TRAINER_LOST.
    local -a missing=()
    local b c
    for b in "${baseline[@]}"; do
        local found=0
        for c in "${current_arr[@]}"; do
            [[ "${c}" == "${b}" ]] && { found=1; break; }
        done
        if [[ ${found} -eq 0 ]]; then
            missing+=("${b}")
        fi
    done
    if [[ ${#missing[@]} -gt 0 ]]; then
        echo "REFUSE TRAINER_LOST (pre-restart recheck): baseline pid(s) no longer discovered: ${missing[*]}"
        echo "       a trainer disappeared between the initial check and the restart"
        return 1
    fi

    # Every current pid (baseline AND any newly-appeared) must be detached.
    local any_refuse=0 new_count=0
    for c in "${current_arr[@]}"; do
        local in_baseline=0
        for b in "${baseline[@]}"; do
            [[ "${c}" == "${b}" ]] && { in_baseline=1; break; }
        done
        if [[ ${in_baseline} -eq 0 ]]; then
            new_count=$((new_count + 1))
            echo "   NEW trainer pid ${c} appeared after baseline check — subject to same cgroup rule"
        fi
        if ! assert_cgroup_safe_for_pid "${c}" "${web_service}"; then
            any_refuse=1
        fi
    done
    if [[ ${any_refuse} -ne 0 ]]; then
        echo "REFUSE ANY_UNSAFE (pre-restart recheck): at least one current trainer is in '${web_service}' cgroup or has unreadable cgroup"
        echo "       fail-closed; detach it first"
        return 1
    fi
    echo "OK pre-restart recheck: ${#baseline[@]} baseline pid(s) still present and safe; ${new_count} new pid(s) also safe"
    return 0
}

# capture_and_validate_trainer_baseline TRAIN_PATTERN WEB_SERVICE
#   One-step baseline capture + isolation validation. Populates the global
#   BASELINE_PIDS array. Return value distinguishes:
#     rc=0  discovery succeeded (0 pids explicitly OR >0 pids) AND every
#           captured pid lives in a cgroup that does NOT contain WEB_SERVICE
#           AND every captured pid's cgroup file is readable.
#     rc=1  BASELINE_LOOKUP_FAIL (pgrep errored) OR BASELINE_UNSAFE (at
#           least one baseline pid is in the web service cgroup or has an
#           unreadable cgroup).
#   Callers MUST exit before any file write when this returns 1.
#   An empty baseline is accepted ONLY on the explicit-no-match path
#   (discover_trainer_pids rc=2). A pgrep error (rc=3) is NEVER silently
#   treated as "no training running".
capture_and_validate_trainer_baseline() {
    local train_pattern="$1" web_service="$2" pids rc
    BASELINE_PIDS=()
    pids=$(discover_trainer_pids "${train_pattern}")
    rc=$?
    case ${rc} in
        0)
            local p
            while IFS= read -r p; do
                [[ -n "${p}" ]] && BASELINE_PIDS+=("${p}")
            done <<<"${pids}"
            echo "   baseline captured: ${#BASELINE_PIDS[@]} pid(s) matching '${train_pattern}': ${BASELINE_PIDS[*]}"
            ;;
        2)
            echo "   baseline captured: 0 pid(s); discovery EXPLICITLY returned no matches (confirmed no-training run)"
            BASELINE_PIDS=()
            ;;
        3)
            echo "FAIL BASELINE_LOOKUP_FAIL: pgrep errored looking up '${train_pattern}'"
            echo "       cannot distinguish 'no trainer' from 'lookup failed'; refusing to proceed"
            echo "       no files have been written and no service will be restarted"
            return 1
            ;;
        *)
            echo "FAIL BASELINE_LOOKUP_FAIL: discover_trainer_pids returned unexpected rc=${rc}"
            return 1
            ;;
    esac
    local any_refuse=0 pid
    for pid in "${BASELINE_PIDS[@]}"; do
        if ! assert_cgroup_safe_for_pid "${pid}" "${web_service}"; then
            any_refuse=1
        fi
    done
    if [[ ${any_refuse} -ne 0 ]]; then
        echo "FAIL BASELINE_UNSAFE: at least one baseline trainer is in '${web_service}' cgroup or has unreadable cgroup"
        echo "       no files have been written and no service will be restarted"
        return 1
    fi
    echo "   baseline validated: all ${#BASELINE_PIDS[@]} pid(s) safe"
    return 0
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
    if [[ ! -e "${live}/portal/flask_app.py" ]]; then
        echo "FATAL: ${live}/portal/flask_app.py missing (wrong LIVE path?)"
        return 1
    fi
    if [[ ! -e "${live}/scripts/start_stack.sh" && ! -e "${live}/start_stack.sh" ]]; then
        echo "FATAL: ${live}/scripts/start_stack.sh missing (wrong LIVE path?)"
        return 1
    fi
    echo "   source files present (worktree build + live checkout)"
    return 0
}

# If someone runs this file directly, run a self-check (no deployment).
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    echo "preflight.sh self-test:"
    check_trainer_isolation 'nonexistent-pattern-xyz' 'symonstack.service'
fi
