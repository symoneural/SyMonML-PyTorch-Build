#!/usr/bin/env bash
# scripts/test-preflight.sh
#
# Self-contained test for scripts/lib/preflight.sh and
# scripts/rollback-react-flask.sh. Uses a disposable user systemd unit
# ("symon-preflight-test.service") and a disposable trainer process marked
# "preflight-fake-train-bin". Never touches production services, production
# cgroups, or the real training process.
#
# What it checks:
#   T1  preflight refuses when trainer cgroup string contains the web service
#       name (synthetic PREFLIGHT_CGROUP_FILE)
#   T2  preflight accepts when trainer cgroup string is clean
#   T3  preflight refuses when cgroup file is unreadable (isolation unverifiable)
#   T4  preflight accepts with the vacuous-OK path when the trainer isn't running
#   T5  REAL systemd: disposable user service spawns a child "fake trainer";
#       preflight reads the real /proc/<pid>/cgroup and refuses
#   T6  REAL systemd: trainer spawned OUTSIDE the service via setsid; preflight
#       accepts
#   T7  rollback script in SKIP_RESTART=1 mode restores backed-up files
#
# Exits 0 on all-pass, non-zero on first failure. Safe to re-run.

set -u

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
# shellcheck source=lib/preflight.sh
source "${REPO_ROOT}/scripts/lib/preflight.sh"

WEB_UNIT="symon-preflight-test"
WEB_FULL="${WEB_UNIT}.service"
TRAINER_MARK="preflight-fake-train-bin"

TMP="$(mktemp -d /tmp/symon-preflight-test-XXXXXX)"
trap '_cleanup' EXIT

_cleanup() {
    systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
    systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true
    # Kill any stray detached trainer from T6
    pkill -f "${TRAINER_MARK}" 2>/dev/null || true
    rm -rf "${TMP}" 2>/dev/null || true
}

pass=0 fail=0
_t() {
    local name="$1" expected_rc="$2" actual_rc="$3"
    if [[ "${actual_rc}" == "${expected_rc}" ]]; then
        echo "PASS ${name} (rc=${actual_rc})"
        pass=$((pass + 1))
    else
        echo "FAIL ${name} (expected rc=${expected_rc}, got ${actual_rc})"
        fail=$((fail + 1))
    fi
}

echo "===================================================================="
echo "scripts/test-preflight.sh starting in ${TMP}"
echo "disposable service: ${WEB_FULL}"
echo "disposable trainer marker: ${TRAINER_MARK}"
echo "===================================================================="

# ---------------------------------------------------------------- T1 mock in
echo
echo "-- T1: synthetic cgroup CONTAINS web service (mocked) --"
cat >"${TMP}/cgroup_in" <<EOF
0::/user.slice/user-1000.slice/user@1000.service/app.slice/${WEB_FULL}
EOF
PREFLIGHT_PGREP="${TMP}/pgrep_mock" PREFLIGHT_CGROUP_FILE="${TMP}/cgroup_in" \
    bash -c "cat >${TMP}/pgrep_mock <<'EOS'
#!/bin/bash
echo 999999
EOS
chmod +x ${TMP}/pgrep_mock
source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t1.out" 2>&1
rc=$?
cat "${TMP}/t1.out" | sed 's/^/   /'
_t T1-refuse-in-cgroup 1 "${rc}"

# ---------------------------------------------------------------- T2 mock out
echo
echo "-- T2: synthetic cgroup DOES NOT contain web service --"
cat >"${TMP}/cgroup_out" <<EOF
0::/user.slice/user-1000.slice/user@1000.service/background.slice/safe-detached.scope
EOF
PREFLIGHT_PGREP="${TMP}/pgrep_mock" PREFLIGHT_CGROUP_FILE="${TMP}/cgroup_out" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t2.out" 2>&1
rc=$?
cat "${TMP}/t2.out" | sed 's/^/   /'
_t T2-accept-out-of-cgroup 0 "${rc}"

# ---------------------------------------------------------------- T3 unreadable
echo
echo "-- T3: cgroup file missing — isolation unverifiable --"
# Pass a nonexistent cgroup file by removing the override and pointing pgrep at
# a PID we are sure does not exist (10 chars of zeros).
cat >"${TMP}/pgrep_ghost" <<'EOS'
#!/bin/bash
echo 1  # init; cgroup readable but let's instead force the unreadable path
# Return a PID that definitely does not exist on this system:
EOS
chmod +x "${TMP}/pgrep_ghost"
# Simpler: make PREFLIGHT_CGROUP_FILE a missing path. Our impl falls back to
# reading /proc/<pid>/cgroup only when PREFLIGHT_CGROUP_FILE is unset. So
# override _cgroup_of indirectly by pointing PREFLIGHT_CGROUP_FILE at a missing
# file — cat will fail, rc=1 (not 2). The implementation treats any non-zero
# as unverifiable → refuse.
PREFLIGHT_PGREP="${TMP}/pgrep_mock" PREFLIGHT_CGROUP_FILE="${TMP}/nonexistent_cgroup_file" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t3.out" 2>&1
rc=$?
cat "${TMP}/t3.out" | sed 's/^/   /'
_t T3-refuse-unreadable-cgroup 1 "${rc}"

# ---------------------------------------------------------------- T4 vacuous
echo
echo "-- T4: no trainer process matching pattern — vacuously OK --"
cat >"${TMP}/pgrep_empty" <<'EOS'
#!/bin/bash
exit 1  # pgrep returns 1 and empty stdout when nothing matches
EOS
chmod +x "${TMP}/pgrep_empty"
PREFLIGHT_PGREP="${TMP}/pgrep_empty" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t4.out" 2>&1
rc=$?
cat "${TMP}/t4.out" | sed 's/^/   /'
_t T4-accept-no-trainer 0 "${rc}"

# ---------------------------------------------------------------- T5 real in-cgroup
echo
echo "-- T5: REAL disposable user service with in-cgroup trainer --"
# Clean any prior instance
systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true

# Create a disposable service that itself spawns a marked "trainer" as a child
# process. The trainer inherits the service's cgroup — exactly the failure mode
# the preflight exists to catch.
cat >"${TMP}/fake_web.sh" <<EOS
#!/usr/bin/env bash
set -u
# Fake trainer lives as a direct child, carrying a unique marker
exec -a "${TRAINER_MARK}-cmdline" sleep 600 &
TRAINER=\$!
echo "fake trainer PID: \${TRAINER}"
# Hold the service process so the trainer keeps its parent & cgroup
wait \${TRAINER}
EOS
chmod +x "${TMP}/fake_web.sh"

if ! systemd-run --user --unit="${WEB_FULL}" --no-block "${TMP}/fake_web.sh" >/dev/null 2>&1; then
    echo "   SKIP: systemd-run --user failed — environment lacks user systemd" >&2
    fail=$((fail + 1))
else
    # Wait up to 5s for the trainer to appear
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        if pgrep -f "${TRAINER_MARK}" >/dev/null 2>&1; then break; fi
        sleep 0.5
    done

    trainer_pid=$(pgrep -f "${TRAINER_MARK}" | head -1)
    echo "   disposable trainer PID=${trainer_pid}"
    if [[ -n "${trainer_pid}" && -r "/proc/${trainer_pid}/cgroup" ]]; then
        echo "   /proc/${trainer_pid}/cgroup =" "$(cat "/proc/${trainer_pid}/cgroup")"
    fi

    # Run the REAL preflight (no mocks) against the live /proc entry
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation '${TRAINER_MARK}' '${WEB_FULL}'" >"${TMP}/t5.out" 2>&1
    rc=$?
    cat "${TMP}/t5.out" | sed 's/^/   /'
    _t T5-REAL-refuse-in-cgroup 1 "${rc}"
fi

# Stop and wait for cgroup to clear
systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true
for _ in 1 2 3 4 5 6; do
    pgrep -f "${TRAINER_MARK}" >/dev/null 2>&1 || break
    sleep 0.5
done
pkill -f "${TRAINER_MARK}" 2>/dev/null || true
sleep 0.5

# ---------------------------------------------------------------- T6 real detached
echo
echo "-- T6: REAL disposable trainer detached via setsid; service also up --"
systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true

# Start the disposable web service WITHOUT a child trainer
cat >"${TMP}/fake_web_only.sh" <<'EOS'
#!/usr/bin/env bash
exec sleep 600
EOS
chmod +x "${TMP}/fake_web_only.sh"
systemd-run --user --unit="${WEB_FULL}" --no-block "${TMP}/fake_web_only.sh" >/dev/null 2>&1
sleep 1

# Spawn the fake trainer detached — a new session, no cgroup inheritance from
# the service.
setsid nohup bash -c "exec -a '${TRAINER_MARK}-cmdline' sleep 600" >/dev/null 2>&1 &
disown
sleep 1
trainer_pid=$(pgrep -f "${TRAINER_MARK}" | head -1)
echo "   detached trainer PID=${trainer_pid}"
if [[ -n "${trainer_pid}" && -r "/proc/${trainer_pid}/cgroup" ]]; then
    echo "   /proc/${trainer_pid}/cgroup =" "$(cat "/proc/${trainer_pid}/cgroup")"
fi

bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation '${TRAINER_MARK}' '${WEB_FULL}'" >"${TMP}/t6.out" 2>&1
rc=$?
cat "${TMP}/t6.out" | sed 's/^/   /'
_t T6-REAL-accept-detached 0 "${rc}"

# Clean up
pkill -f "${TRAINER_MARK}" 2>/dev/null || true
systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true

# ---------------------------------------------------------------- T7 rollback
echo
echo "-- T7: rollback restores files in SKIP_RESTART=1 mode --"
FAKE_LIVE="${TMP}/fake_live"
FAKE_BACKUP="${TMP}/fake_backup"
mkdir -p "${FAKE_LIVE}/portal/js" "${FAKE_BACKUP}/portal/js"

# "Current" (deployed) state
echo "DEPLOYED_FLASK_CONTENT" > "${FAKE_LIVE}/portal/flask_app.py"
echo "DEPLOYED_CHAT_JS" > "${FAKE_LIVE}/portal/js/chat_app.js"
# Backup content (what rollback should restore)
echo "ORIGINAL_SERVER_PY" > "${FAKE_BACKUP}/portal/server.py"
echo "ORIGINAL_RUN_PORTAL_SH" > "${FAKE_BACKUP}/portal/run_portal.sh"
echo "ORIGINAL_CHAT_JS" > "${FAKE_BACKUP}/portal/js/chat_app.js"

# Rollback (SKIP_RESTART=1 skips systemctl and curl)
# Use TRAIN_PATTERN that definitely matches nothing so the preflight passes.
BACKUP="${FAKE_BACKUP}" LIVE="${FAKE_LIVE}" WEB_SERVICE="${WEB_UNIT}" \
    TRAIN_PATTERN="__preflight_test_absent_pattern_${RANDOM}__" SKIP_RESTART=1 \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" >"${TMP}/t7.out" 2>&1
rc=$?
cat "${TMP}/t7.out" | sed 's/^/   /'
_t T7a-rollback-rc 0 "${rc}"

# Verify the files are what we expected
if grep -q ORIGINAL_SERVER_PY "${FAKE_LIVE}/portal/server.py" 2>/dev/null \
   && grep -q ORIGINAL_RUN_PORTAL_SH "${FAKE_LIVE}/portal/run_portal.sh" 2>/dev/null \
   && grep -q ORIGINAL_CHAT_JS "${FAKE_LIVE}/portal/js/chat_app.js" 2>/dev/null; then
    _t T7b-rollback-restored-files 0 0
else
    echo "   state after rollback:"
    for f in portal/server.py portal/run_portal.sh portal/js/chat_app.js portal/flask_app.py; do
        if [[ -f "${FAKE_LIVE}/${f}" ]]; then
            echo "     ${f}: $(cat "${FAKE_LIVE}/${f}")"
        else
            echo "     ${f}: MISSING"
        fi
    done
    _t T7b-rollback-restored-files 0 1
fi

echo
echo "===================================================================="
echo "preflight tests: ${pass} pass, ${fail} fail"
echo "===================================================================="
[[ ${fail} -eq 0 ]] && exit 0 || exit 1
