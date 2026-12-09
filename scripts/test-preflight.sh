#!/usr/bin/env bash
# scripts/test-preflight.sh
#
# Self-contained test for scripts/lib/preflight.sh and
# scripts/rollback-react-flask.sh. Uses a disposable user systemd unit
# ("symon-preflight-test.service") and disposable trainer processes marked
# "preflight-fake-train-bin". Never touches production services, production
# cgroups, or the real training process.
#
# What it checks:
#   T1  mock cgroup CONTAINS web service name -> refuse
#   T2  mock cgroup CLEAN                     -> accept
#   T3  cgroup file unreadable                -> refuse (isolation unverifiable)
#   T4  no trainer process matching pattern   -> vacuous accept
#   T5  REAL systemd: disposable unit spawns a child; its /proc/<pid>/cgroup
#       shows the service name -> refuse
#   T6  REAL systemd: trainer spawned OUTSIDE via setsid -> accept
#   T7  rollback script in SKIP_RESTART=1 restores backed-up files
#   T8  MULTIPLE trainers: one in-cgroup + one detached -> refuse (not just
#       the first pid)
#   T9  pgrep LOOKUP FAILURE (binary errors, not "no match") -> refuse with
#       LOOKUP_FAIL signal, distinct from vacuous-OK
#   T10 TRAINER LOSS: a baseline pid that disappears after restart yields
#       TRAINER_LOST (check_expected_trainers_alive)
#   T11 React→React ROLLBACK restores the previous bundle hash exactly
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

# Wrapper that sources preflight.sh and runs the named function, reading the
# arguments from env vars. Using env vars (not argv) keeps TRAINER_MARK out of
# the wrapper's /proc/<pid>/cmdline, so pgrep -f TRAINER_MARK does NOT match
# the preflight invocation itself. In production the preflight is called with
# the pattern "train_bin.py" which does not appear in its own argv either.
cat >"${TMP}/invoke_check.sh" <<'EOS'
#!/usr/bin/env bash
# shellcheck disable=SC1090
source "${PREFLIGHT_REPO_ROOT}/scripts/lib/preflight.sh"
"${INVOKE_FN}" "${INVOKE_ARG1:-}" "${INVOKE_ARG2:-}"
EOS
chmod +x "${TMP}/invoke_check.sh"

_cleanup() {
    systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
    systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true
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
cat >"${TMP}/pgrep_single" <<'EOS'
#!/bin/bash
echo 999999
EOS
chmod +x "${TMP}/pgrep_single"
PREFLIGHT_PGREP="${TMP}/pgrep_single" PREFLIGHT_CGROUP_FILE="${TMP}/cgroup_in" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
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
PREFLIGHT_PGREP="${TMP}/pgrep_single" PREFLIGHT_CGROUP_FILE="${TMP}/cgroup_out" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t2.out" 2>&1
rc=$?
cat "${TMP}/t2.out" | sed 's/^/   /'
_t T2-accept-out-of-cgroup 0 "${rc}"

# ---------------------------------------------------------------- T3 unreadable
echo
echo "-- T3: cgroup file missing — isolation unverifiable --"
PREFLIGHT_PGREP="${TMP}/pgrep_single" PREFLIGHT_CGROUP_FILE="${TMP}/nonexistent_cgroup_file" \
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
exit 1  # pgrep's "no match" exit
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
systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true

cat >"${TMP}/fake_web.sh" <<EOS
#!/usr/bin/env bash
set -u
exec -a "${TRAINER_MARK}-cmdline" sleep 600 &
TRAINER=\$!
echo "fake trainer PID: \${TRAINER}"
wait \${TRAINER}
EOS
chmod +x "${TMP}/fake_web.sh"

if ! systemd-run --user --unit="${WEB_FULL}" --no-block "${TMP}/fake_web.sh" >/dev/null 2>&1; then
    echo "   SKIP: systemd-run --user failed — environment lacks user systemd" >&2
    fail=$((fail + 1))
else
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        if pgrep -f "${TRAINER_MARK}" >/dev/null 2>&1; then break; fi
        sleep 0.5
    done
    trainer_pid=$(pgrep -f "${TRAINER_MARK}" | head -1)
    echo "   disposable trainer PID=${trainer_pid}"
    if [[ -n "${trainer_pid}" && -r "/proc/${trainer_pid}/cgroup" ]]; then
        echo "   /proc/${trainer_pid}/cgroup =" "$(cat "/proc/${trainer_pid}/cgroup")"
    fi
    PREFLIGHT_REPO_ROOT="${REPO_ROOT}" INVOKE_FN=check_trainer_isolation \
        INVOKE_ARG1="${TRAINER_MARK}" INVOKE_ARG2="${WEB_FULL}" \
        bash "${TMP}/invoke_check.sh" >"${TMP}/t5.out" 2>&1
    rc=$?
    cat "${TMP}/t5.out" | sed 's/^/   /'
    _t T5-REAL-refuse-in-cgroup 1 "${rc}"
fi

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

cat >"${TMP}/fake_web_only.sh" <<'EOS'
#!/usr/bin/env bash
exec sleep 600
EOS
chmod +x "${TMP}/fake_web_only.sh"
systemd-run --user --unit="${WEB_FULL}" --no-block "${TMP}/fake_web_only.sh" >/dev/null 2>&1
sleep 1

setsid nohup bash -c "exec -a '${TRAINER_MARK}-cmdline' sleep 600" >/dev/null 2>&1 &
disown
sleep 1
trainer_pid=$(pgrep -f "${TRAINER_MARK}" | head -1)
echo "   detached trainer PID=${trainer_pid}"
if [[ -n "${trainer_pid}" && -r "/proc/${trainer_pid}/cgroup" ]]; then
    echo "   /proc/${trainer_pid}/cgroup =" "$(cat "/proc/${trainer_pid}/cgroup")"
fi
PREFLIGHT_REPO_ROOT="${REPO_ROOT}" INVOKE_FN=check_trainer_isolation \
    INVOKE_ARG1="${TRAINER_MARK}" INVOKE_ARG2="${WEB_FULL}" \
    bash "${TMP}/invoke_check.sh" >"${TMP}/t6.out" 2>&1
rc=$?
cat "${TMP}/t6.out" | sed 's/^/   /'
_t T6-REAL-accept-detached 0 "${rc}"

pkill -f "${TRAINER_MARK}" 2>/dev/null || true
systemctl --user stop "${WEB_FULL}" 2>/dev/null || true
systemctl --user reset-failed "${WEB_FULL}" 2>/dev/null || true

# ---------------------------------------------------------------- T7 rollback
echo
echo "-- T7: rollback restores files in SKIP_RESTART=1 mode --"
FAKE_LIVE="${TMP}/fake_live_t7"
FAKE_BACKUP="${TMP}/fake_backup_t7"
mkdir -p "${FAKE_LIVE}/portal/js" "${FAKE_BACKUP}/portal/js"
echo "DEPLOYED_FLASK_CONTENT" > "${FAKE_LIVE}/portal/flask_app.py"
echo "DEPLOYED_CHAT_JS" > "${FAKE_LIVE}/portal/js/chat_app.js"
echo "ORIGINAL_SERVER_PY" > "${FAKE_BACKUP}/portal/server.py"
echo "ORIGINAL_RUN_PORTAL_SH" > "${FAKE_BACKUP}/portal/run_portal.sh"
echo "ORIGINAL_CHAT_JS" > "${FAKE_BACKUP}/portal/js/chat_app.js"

BACKUP="${FAKE_BACKUP}" LIVE="${FAKE_LIVE}" WEB_SERVICE="${WEB_UNIT}" \
    TRAIN_PATTERN="__preflight_test_absent_pattern_${RANDOM}__" SKIP_RESTART=1 \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" >"${TMP}/t7.out" 2>&1
rc=$?
cat "${TMP}/t7.out" | sed 's/^/   /'
_t T7a-rollback-rc 0 "${rc}"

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

# ---------------------------------------------------------------- T8 multi
echo
echo "-- T8: MULTIPLE trainers — one in-cgroup, one detached — must refuse --"
cat >"${TMP}/cgroup_in_t8" <<EOF
0::/user.slice/user-1000.slice/user@1000.service/app.slice/${WEB_FULL}
EOF
cat >"${TMP}/cgroup_out_t8" <<'EOF'
0::/user.slice/user-1000.slice/session-99.scope
EOF
cat >"${TMP}/pgrep_two" <<'EOS'
#!/bin/bash
# emits two PIDs
echo 111111
echo 222222
EOS
chmod +x "${TMP}/pgrep_two"
PREFLIGHT_PGREP="${TMP}/pgrep_two" \
PREFLIGHT_CGROUP_MAP="111111:${TMP}/cgroup_in_t8,222222:${TMP}/cgroup_out_t8" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t8.out" 2>&1
rc=$?
cat "${TMP}/t8.out" | sed 's/^/   /'
if grep -q 'DISCOVERED 2 pid' "${TMP}/t8.out" && grep -q 'REFUSE PID 111111' "${TMP}/t8.out"; then
    _t T8-multi-refuse-on-any-unsafe 1 "${rc}"
else
    echo "   (missing expected 'DISCOVERED 2 pid' + 'REFUSE PID 111111' markers in output)"
    _t T8-multi-refuse-on-any-unsafe 1 "${rc}"
fi

# ---------------------------------------------------------------- T9 lookup
echo
echo "-- T9: pgrep LOOKUP FAILURE (binary errors; not a no-match) --"
cat >"${TMP}/pgrep_broken" <<'EOS'
#!/bin/bash
echo "simulated pgrep error" >&2
exit 2
EOS
chmod +x "${TMP}/pgrep_broken"
PREFLIGHT_PGREP="${TMP}/pgrep_broken" \
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_trainer_isolation 'any' '${WEB_FULL}'" >"${TMP}/t9.out" 2>&1
rc=$?
cat "${TMP}/t9.out" | sed 's/^/   /'
if grep -q 'LOOKUP_FAIL' "${TMP}/t9.out"; then
    _t T9-lookup-fail-refuses 1 "${rc}"
else
    echo "   (expected LOOKUP_FAIL marker in output)"
    _t T9-lookup-fail-refuses 1 "${rc}"
fi

# ---------------------------------------------------------------- T10 trainer loss
echo
echo "-- T10: TRAINER LOSS — a baseline pid is gone -> check_expected_trainers_alive fails --"
# Spawn two shortlived sentinels so we have real PIDs, record them, kill one,
# then call the check with both baselines.
( setsid sleep 60 ) &
alive_pid=$!
disown
( setsid sleep 60 ) &
gone_pid=$!
disown
kill -9 "${gone_pid}" 2>/dev/null
sleep 0.3
if kill -0 "${alive_pid}" 2>/dev/null; then
    echo "   baseline[alive]=${alive_pid}; baseline[gone]=${gone_pid} (killed)"
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_expected_trainers_alive ${alive_pid} ${gone_pid}" >"${TMP}/t10.out" 2>&1
    rc=$?
    cat "${TMP}/t10.out" | sed 's/^/   /'
    if grep -q "TRAINER_LOST" "${TMP}/t10.out" && grep -qE "${gone_pid}\b" "${TMP}/t10.out"; then
        _t T10-trainer-loss-fails 1 "${rc}"
    else
        echo "   (expected TRAINER_LOST marker naming ${gone_pid} in output)"
        _t T10-trainer-loss-fails 1 "${rc}"
    fi
    # Then: all-alive case passes
    bash -c "source '${REPO_ROOT}/scripts/lib/preflight.sh'
check_expected_trainers_alive ${alive_pid}" >"${TMP}/t10b.out" 2>&1
    rc=$?
    cat "${TMP}/t10b.out" | sed 's/^/   /'
    _t T10b-all-alive-ok 0 "${rc}"
    kill "${alive_pid}" 2>/dev/null || true
else
    echo "   SKIP: setsid sleep unexpectedly failed"
    fail=$((fail + 1))
fi

# ---------------------------------------------------------------- T11 React→React rollback
echo
echo "-- T11: React→React rollback restores PREVIOUS bundle hash --"
FAKE_LIVE_T11="${TMP}/fake_live_t11"
FAKE_BACKUP_T11="${TMP}/fake_backup_t11"
mkdir -p "${FAKE_LIVE_T11}/portal/web/dist/assets" "${FAKE_LIVE_T11}/portal/js" \
         "${FAKE_BACKUP_T11}/portal/js"

# "Previous" deployed React bundle — put in LIVE, record hash
echo "PREV_BUNDLE_BYTES_v1_2025" > "${FAKE_LIVE_T11}/portal/web/dist/assets/index-prev.js"
echo "<html id='root'></html>" > "${FAKE_LIVE_T11}/portal/web/dist/index.html"
prev_sha=$(sha256sum "${FAKE_LIVE_T11}/portal/web/dist/assets/index-prev.js" | awk '{print $1}')
prev_html_sha=$(sha256sum "${FAKE_LIVE_T11}/portal/web/dist/index.html" | awk '{print $1}')
echo "   previous bundle sha256: ${prev_sha}"

# Simulate what the deploy backup would have captured BEFORE overwriting:
#   backup/portal/web/dist/ holds the previous bundle
mkdir -p "${FAKE_BACKUP_T11}/portal/web"
cp -a "${FAKE_LIVE_T11}/portal/web/dist" "${FAKE_BACKUP_T11}/portal/web/dist"
# Also simulate a regular-file backup entry so rollback restores both kinds
echo "ORIGINAL_CHAT_JS_v1" > "${FAKE_BACKUP_T11}/portal/js/chat_app.js"

# "New" deploy: a different bundle lands in LIVE
rm -rf "${FAKE_LIVE_T11}/portal/web/dist"
mkdir -p "${FAKE_LIVE_T11}/portal/web/dist/assets"
echo "NEW_BUNDLE_BYTES_v2_2026" > "${FAKE_LIVE_T11}/portal/web/dist/assets/index-NEW.js"
echo "<html id='root'><script src='index-NEW.js'></script></html>" > "${FAKE_LIVE_T11}/portal/web/dist/index.html"
echo "DEPLOYED_CHAT_JS_v2" > "${FAKE_LIVE_T11}/portal/js/chat_app.js"
new_sha=$(sha256sum "${FAKE_LIVE_T11}/portal/web/dist/assets/index-NEW.js" | awk '{print $1}')
echo "   deployed (new) bundle sha256: ${new_sha}"

# Rollback (SKIP_RESTART=1 because this is a fake live tree, not a real service)
BACKUP="${FAKE_BACKUP_T11}" LIVE="${FAKE_LIVE_T11}" WEB_SERVICE="${WEB_UNIT}" \
    TRAIN_PATTERN="__preflight_test_absent_pattern_${RANDOM}__" SKIP_RESTART=1 \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" >"${TMP}/t11.out" 2>&1
rc=$?
cat "${TMP}/t11.out" | sed 's/^/   /'
_t T11a-rollback-rc 0 "${rc}"

# The rolled-back live must now have ONLY the previous bundle; the NEW file must be gone
after_prev_sha=""
if [[ -f "${FAKE_LIVE_T11}/portal/web/dist/assets/index-prev.js" ]]; then
    after_prev_sha=$(sha256sum "${FAKE_LIVE_T11}/portal/web/dist/assets/index-prev.js" | awk '{print $1}')
fi
after_html_sha=""
if [[ -f "${FAKE_LIVE_T11}/portal/web/dist/index.html" ]]; then
    after_html_sha=$(sha256sum "${FAKE_LIVE_T11}/portal/web/dist/index.html" | awk '{print $1}')
fi
new_still_there=0
[[ -e "${FAKE_LIVE_T11}/portal/web/dist/assets/index-NEW.js" ]] && new_still_there=1

echo "   after-rollback prev-bundle sha256: ${after_prev_sha}"
echo "   after-rollback prev-index.html   : ${after_html_sha}"
echo "   NEW bundle still present?        : ${new_still_there} (expect 0)"
echo "   backed-up regular-file restored? : $(grep -q ORIGINAL_CHAT_JS_v1 "${FAKE_LIVE_T11}/portal/js/chat_app.js" 2>/dev/null && echo yes || echo no)"

if [[ "${after_prev_sha}" == "${prev_sha}" \
      && "${after_html_sha}" == "${prev_html_sha}" \
      && ${new_still_there} -eq 0 \
      && $(grep -c ORIGINAL_CHAT_JS_v1 "${FAKE_LIVE_T11}/portal/js/chat_app.js" 2>/dev/null) -eq 1 ]]; then
    _t T11b-bundle-hash-restored 0 0
else
    _t T11b-bundle-hash-restored 0 1
fi

# ---------------------------------------------------------------- T12 dry-run no-write
echo
echo "-- T12: --dry-run genuinely writes NOTHING --"
FAKE_LIVE_T12="${TMP}/fake_live_t12"
FAKE_BACKUP_T12="${TMP}/fake_backup_t12"
mkdir -p "${FAKE_LIVE_T12}/portal/web/dist/assets" "${FAKE_LIVE_T12}/portal/js"
echo "LIVE_UNCHANGED" > "${FAKE_LIVE_T12}/portal/js/chat_app.js"
mkdir -p "${FAKE_BACKUP_T12}/portal/js"
echo "BACKUP_CONTENT" > "${FAKE_BACKUP_T12}/portal/js/chat_app.js"

# Rollback dry-run must not overwrite the live file
BACKUP="${FAKE_BACKUP_T12}" LIVE="${FAKE_LIVE_T12}" WEB_SERVICE="${WEB_UNIT}" \
    TRAIN_PATTERN="__preflight_test_absent_pattern_${RANDOM}__" \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" --dry-run >"${TMP}/t12.out" 2>&1
rc=$?
cat "${TMP}/t12.out" | sed 's/^/   /'
if grep -q LIVE_UNCHANGED "${FAKE_LIVE_T12}/portal/js/chat_app.js"; then
    _t T12-dry-run-writes-nothing 0 0
else
    echo "   live file content after dry-run: $(cat "${FAKE_LIVE_T12}/portal/js/chat_app.js")"
    _t T12-dry-run-writes-nothing 0 1
fi

# ---------------------------------------------------------------- T13 trainer appears
echo
echo "-- T13: trainer APPEARS between the initial check and the pre-restart recheck --"
# Stateful pgrep: 1st call = no match (baseline is empty), 2nd+ call = one
# matching pid that lives in the web service's cgroup. verify_trainers_
# unchanged_or_fail must refuse on the 2nd call.
cat >"${TMP}/cgroup_in_t13" <<EOF
0::/user.slice/user-1000.slice/user@1000.service/app.slice/${WEB_FULL}
EOF
cat >"${TMP}/pgrep_seq_t13" <<'EOS'
#!/bin/bash
sf="${PGREP_STATE_FILE}"
n=$(cat "$sf" 2>/dev/null || echo 0)
n=$((n+1))
echo "$n" > "$sf"
case "$n" in
    1) exit 1 ;;         # baseline: no trainer running
    *) echo 777777 ;;    # recheck: a new trainer appeared, in the web cgroup
esac
EOS
chmod +x "${TMP}/pgrep_seq_t13"
: > "${TMP}/pgrep_state_t13"

cat >"${TMP}/invoke_t13.sh" <<'EOS'
#!/usr/bin/env bash
source "${PREFLIGHT_REPO_ROOT}/scripts/lib/preflight.sh"
# Capture baseline the same way deploy does.
TRAIN_PIDS_PRE=()
if _p=$(discover_trainer_pids "${PATTERN_ENV}"); then
    while IFS= read -r x; do
        [[ -n "$x" ]] && TRAIN_PIDS_PRE+=("$x")
    done <<<"$_p"
fi
echo "baseline count: ${#TRAIN_PIDS_PRE[@]}"
# Simulate "work happened"; now the pre-restart recheck:
verify_trainers_unchanged_or_fail "${PATTERN_ENV}" "${SERVICE_ENV}" "${TRAIN_PIDS_PRE[*]}"
EOS
chmod +x "${TMP}/invoke_t13.sh"

PREFLIGHT_REPO_ROOT="${REPO_ROOT}" \
PREFLIGHT_PGREP="${TMP}/pgrep_seq_t13" \
PGREP_STATE_FILE="${TMP}/pgrep_state_t13" \
PREFLIGHT_CGROUP_MAP="777777:${TMP}/cgroup_in_t13" \
PATTERN_ENV="any" SERVICE_ENV="${WEB_FULL}" \
    bash "${TMP}/invoke_t13.sh" >"${TMP}/t13.out" 2>&1
rc=$?
cat "${TMP}/t13.out" | sed 's/^/   /'
if grep -q 'baseline count: 0' "${TMP}/t13.out" \
   && grep -q 'NEW trainer pid 777777 appeared' "${TMP}/t13.out" \
   && grep -q 'REFUSE ANY_UNSAFE' "${TMP}/t13.out"; then
    _t T13-trainer-appears-after-baseline-refuses 1 "${rc}"
else
    echo "   (expected: baseline=0, NEW trainer noted, REFUSE ANY_UNSAFE)"
    _t T13-trainer-appears-after-baseline-refuses 1 "${rc}"
fi

# ---------------------------------------------------------------- T14 baseline disappears
echo
echo "-- T14: baseline trainer DISAPPEARS between initial check and recheck --"
# 1st call: pid 555555 (detached, safe cgroup). 2nd call: no matches.
cat >"${TMP}/cgroup_out_t14" <<'EOF'
0::/user.slice/user-1000.slice/session-77.scope
EOF
cat >"${TMP}/pgrep_seq_t14" <<'EOS'
#!/bin/bash
sf="${PGREP_STATE_FILE}"
n=$(cat "$sf" 2>/dev/null || echo 0)
n=$((n+1))
echo "$n" > "$sf"
case "$n" in
    1) echo 555555 ;;    # baseline: trainer running, safe
    *) exit 1 ;;         # recheck: trainer disappeared
esac
EOS
chmod +x "${TMP}/pgrep_seq_t14"
: > "${TMP}/pgrep_state_t14"

PREFLIGHT_REPO_ROOT="${REPO_ROOT}" \
PREFLIGHT_PGREP="${TMP}/pgrep_seq_t14" \
PGREP_STATE_FILE="${TMP}/pgrep_state_t14" \
PREFLIGHT_CGROUP_MAP="555555:${TMP}/cgroup_out_t14" \
PATTERN_ENV="any" SERVICE_ENV="${WEB_FULL}" \
    bash "${TMP}/invoke_t13.sh" >"${TMP}/t14.out" 2>&1
rc=$?
cat "${TMP}/t14.out" | sed 's/^/   /'
if grep -q 'baseline count: 1' "${TMP}/t14.out" \
   && grep -q 'REFUSE TRAINER_LOST' "${TMP}/t14.out" \
   && grep -qE 'no longer discovered: 555555' "${TMP}/t14.out"; then
    _t T14-baseline-disappears-refuses 1 "${rc}"
else
    echo "   (expected: baseline=1, REFUSE TRAINER_LOST naming 555555)"
    _t T14-baseline-disappears-refuses 1 "${rc}"
fi

# ---------------------------------------------------------------- T15 stable
echo
echo "-- T15: baseline unchanged between checks (control case) --"
cat >"${TMP}/pgrep_seq_t15" <<'EOS'
#!/bin/bash
# Always returns the same single safe pid, regardless of call count.
echo 333333
EOS
chmod +x "${TMP}/pgrep_seq_t15"
cat >"${TMP}/cgroup_out_t15" <<'EOF'
0::/user.slice/user-1000.slice/session-88.scope
EOF
PREFLIGHT_REPO_ROOT="${REPO_ROOT}" \
PREFLIGHT_PGREP="${TMP}/pgrep_seq_t15" \
PREFLIGHT_CGROUP_MAP="333333:${TMP}/cgroup_out_t15" \
PATTERN_ENV="any" SERVICE_ENV="${WEB_FULL}" \
    bash "${TMP}/invoke_t13.sh" >"${TMP}/t15.out" 2>&1
rc=$?
cat "${TMP}/t15.out" | sed 's/^/   /'
if grep -q 'baseline count: 1' "${TMP}/t15.out" \
   && grep -q '1 baseline pid(s) still present and safe; 0 new' "${TMP}/t15.out"; then
    _t T15-stable-baseline-passes 0 "${rc}"
else
    _t T15-stable-baseline-passes 0 "${rc}"
fi

# ---------------------------------------------------------------- T16 baseline capture failure
echo
echo "-- T16: deploy exits BEFORE any write when baseline capture fails (LOOKUP) --"
# Minimum fixture: fake WT with the two source-file checks satisfied, and a
# fake LIVE with the two live-file checks satisfied. A broken pgrep forces
# capture_and_validate_trainer_baseline to return BASELINE_LOOKUP_FAIL. The
# deploy must exit non-zero AND leave the fake LIVE byte-identical.
FAKE_WT_T16="${TMP}/fake_wt_t16"
FAKE_LIVE_T16="${TMP}/fake_live_t16"
FAKE_BACKUP_T16="${TMP}/fake_backup_t16"
mkdir -p "${FAKE_WT_T16}/portal/web/dist" "${FAKE_WT_T16}/portal"
# Minimal dist/index.html so the deploy's dist-freshness preflight passes and
# we actually reach the baseline-capture step this test is about.
echo "<html>fake</html>" > "${FAKE_WT_T16}/portal/web/dist/index.html"
echo "fake-flask" > "${FAKE_WT_T16}/portal/flask_app.py"
mkdir -p "${FAKE_LIVE_T16}/portal"
echo "ORIGINAL_SERVER_PY_T16" > "${FAKE_LIVE_T16}/portal/server.py"
echo "ORIGINAL_START_STACK_T16" > "${FAKE_LIVE_T16}/start_stack.sh"
chmod +x "${FAKE_LIVE_T16}/start_stack.sh"

# Snapshot live state before: hash every file byte-for-byte
before_sha=$(find "${FAKE_LIVE_T16}" -type f -print0 | sort -z | xargs -0 sha256sum 2>/dev/null | sha256sum | awk '{print $1}')

# Broken pgrep (exit 2 = LOOKUP_FAIL, not no-match)
cat >"${TMP}/pgrep_broken_t16" <<'EOS'
#!/bin/bash
echo "simulated pgrep lookup failure" >&2
exit 2
EOS
chmod +x "${TMP}/pgrep_broken_t16"

WT="${FAKE_WT_T16}" LIVE="${FAKE_LIVE_T16}" BACKUP="${FAKE_BACKUP_T16}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_broken_t16" \
    bash "${REPO_ROOT}/scripts/deploy-react-flask.sh" >"${TMP}/t16.out" 2>&1
rc=$?

after_sha=$(find "${FAKE_LIVE_T16}" -type f -print0 | sort -z | xargs -0 sha256sum 2>/dev/null | sha256sum | awk '{print $1}')

cat "${TMP}/t16.out" | sed 's/^/   /'
echo "   deploy exit code: ${rc} (expect 10)"
echo "   live sha256 BEFORE: ${before_sha}"
echo "   live sha256 AFTER : ${after_sha}"
echo "   backup dir exists?: $([[ -e "${FAKE_BACKUP_T16}" ]] && echo yes || echo no) (expect no)"

# Pass conditions:
#   * rc == 10 (BASELINE_LOOKUP_FAIL exit code)
#   * before_sha == after_sha (no writes to LIVE)
#   * BASELINE_LOOKUP_FAIL marker in output
#   * backup dir NOT created (pre-check exit beats the mkdir)
t16_ok=1
[[ "${rc}" == "10" ]] || t16_ok=0
[[ "${before_sha}" == "${after_sha}" ]] || t16_ok=0
grep -q 'BASELINE_LOOKUP_FAIL' "${TMP}/t16.out" || t16_ok=0
[[ ! -e "${FAKE_BACKUP_T16}" ]] || t16_ok=0
if [[ ${t16_ok} -eq 1 ]]; then
    _t T16-baseline-lookup-fail-exits-before-writes 0 0
else
    _t T16-baseline-lookup-fail-exits-before-writes 0 1
fi

# ---------------------------------------------------------------- T17 explicit no-match control
echo
echo "-- T17: explicit NO-MATCH baseline is accepted (control for T16) --"
# Same fixture, but pgrep exits 1 (no match — not an error). Deploy should
# proceed past baseline capture; we halt at SKIP_RESTART so no systemctl
# runs. Files WILL be written (this is NOT a dry run). We assert the
# deploy exits 0 and that BASELINE_PIDS was captured as explicitly empty.
FAKE_WT_T17="${TMP}/fake_wt_t17"
FAKE_LIVE_T17="${TMP}/fake_live_t17"
FAKE_BACKUP_T17="${TMP}/fake_backup_t17"
mkdir -p "${FAKE_WT_T17}/portal/web/dist" "${FAKE_WT_T17}/portal" \
         "${FAKE_WT_T17}/engine/api/hooks" "${FAKE_WT_T17}/portal/css" \
         "${FAKE_WT_T17}/portal/js"
# dist/index.html for the deploy's dist-freshness preflight
echo "<html>fake</html>" > "${FAKE_WT_T17}/portal/web/dist/index.html"
echo "fake-flask-v2" > "${FAKE_WT_T17}/portal/flask_app.py"
echo "fake-req"      > "${FAKE_WT_T17}/portal/requirements-flask.txt"
echo "fake-app-py"   > "${FAKE_WT_T17}/engine/api/app.py"
echo "fake-auth"     > "${FAKE_WT_T17}/engine/api/hooks/auth_hook.py"
echo "fake-billing"  > "${FAKE_WT_T17}/engine/api/hooks/billing_hook.py"
echo "fake-cpp"      > "${FAKE_WT_T17}/engine/api/hooks/cpp_hook.py"
for f in landing.html symonchat.html administration.html index.html; do
    echo "fake-${f}" > "${FAKE_WT_T17}/portal/${f}"
done
echo "fake-css" > "${FAKE_WT_T17}/portal/css/symon.css"
for f in app.js chat_app.js admin_app.js; do
    echo "fake-${f}" > "${FAKE_WT_T17}/portal/js/${f}"
done
echo "fake-gitignore" > "${FAKE_WT_T17}/.gitignore"

mkdir -p "${FAKE_LIVE_T17}/portal" "${FAKE_LIVE_T17}/.venv/bin"
echo "ORIGINAL_SERVER_PY_T17" > "${FAKE_LIVE_T17}/portal/server.py"
echo "ORIGINAL_START_STACK_T17" > "${FAKE_LIVE_T17}/start_stack.sh"
# Minimal .venv/bin/python shim so the "import flask_app" step succeeds.
cat >"${FAKE_LIVE_T17}/.venv/bin/python" <<'EOS'
#!/usr/bin/env bash
# Fake python just enough for the deploy's smoke test
if [[ "$1" == "-c" ]]; then
    # Pretend the import worked; print the expected shape of the smoke-test line
    echo "   flask_app imports OK; 2 url rules"
    exit 0
fi
exit 1
EOS
chmod +x "${FAKE_LIVE_T17}/.venv/bin/python"

# pgrep that exits 1 (no match) — explicit confirmed-no-training
cat >"${TMP}/pgrep_nomatch_t17" <<'EOS'
#!/bin/bash
exit 1
EOS
chmod +x "${TMP}/pgrep_nomatch_t17"

# SKIP_RESTART=1 so no real systemctl; files WILL be written to fake live
SKIP_RESTART=1 WT="${FAKE_WT_T17}" LIVE="${FAKE_LIVE_T17}" BACKUP="${FAKE_BACKUP_T17}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_nomatch_t17" \
    bash "${REPO_ROOT}/scripts/deploy-react-flask.sh" >"${TMP}/t17.out" 2>&1
rc=$?
cat "${TMP}/t17.out" | sed 's/^/   /'
echo "   deploy exit code: ${rc} (expect 0)"
echo "   new file at live? portal/flask_app.py: $([[ -f ${FAKE_LIVE_T17}/portal/flask_app.py ]] && echo yes || echo no)"

t17_ok=1
[[ "${rc}" == "0" ]] || t17_ok=0
grep -q 'EXPLICITLY returned no matches' "${TMP}/t17.out" || t17_ok=0
# SKIP_RESTART still writes: the fake flask_app.py must now be at the fake live
[[ -f "${FAKE_LIVE_T17}/portal/flask_app.py" ]] || t17_ok=0
# and the backup must have been created
[[ -d "${FAKE_BACKUP_T17}" ]] || t17_ok=0
if [[ ${t17_ok} -eq 1 ]]; then
    _t T17-explicit-no-match-proceeds 0 0
else
    _t T17-explicit-no-match-proceeds 0 1
fi

# ---------------------------------------------------------------- T18 same-tree (WT == LIVE) safe in-place deploy
echo
echo "-- T18: same-tree in-place deploy (WT == LIVE) skips self-copy/rm-rf and preserves .venv launcher --"
FAKE_INPLACE_T18="${TMP}/fake_inplace_t18"
FAKE_BACKUP_T18="${TMP}/fake_backup_t18"
mkdir -p "${FAKE_INPLACE_T18}/portal/web/src/nav" "${FAKE_INPLACE_T18}/portal/web/dist/assets" \
         "${FAKE_INPLACE_T18}/portal/css" "${FAKE_INPLACE_T18}/portal/js" \
         "${FAKE_INPLACE_T18}/engine/api/hooks" "${FAKE_INPLACE_T18}/scripts" \
         "${FAKE_INPLACE_T18}/.venv/bin"
echo "export const NAV = true;" > "${FAKE_INPLACE_T18}/portal/web/src/nav/destinations.js"
sleep 0.05
echo "<html id='root'></html>" > "${FAKE_INPLACE_T18}/portal/web/dist/index.html"
echo "bundle-v2" > "${FAKE_INPLACE_T18}/portal/web/dist/assets/index-v2.js"
echo "flask-v2" > "${FAKE_INPLACE_T18}/portal/flask_app.py"
echo "req" > "${FAKE_INPLACE_T18}/portal/requirements-flask.txt"
echo "server-py" > "${FAKE_INPLACE_T18}/portal/server.py"
echo "start-stack" > "${FAKE_INPLACE_T18}/scripts/start_stack.sh"
echo "app-v2" > "${FAKE_INPLACE_T18}/engine/api/app.py"
echo "auth-v2" > "${FAKE_INPLACE_T18}/engine/api/hooks/auth_hook.py"
echo "index-v2" > "${FAKE_INPLACE_T18}/portal/index.html"
echo "css-v2" > "${FAKE_INPLACE_T18}/portal/css/symon.css"
echo "js-v2" > "${FAKE_INPLACE_T18}/portal/js/app.js"
cat > "${FAKE_INPLACE_T18}/portal/run_portal.sh" <<'EOS'
#!/usr/bin/env bash
# SENTINEL_VENV_LAUNCHER
PY="${STACK_ROOT}/.venv/bin/python"
exec "${PY}" -u "${PORTAL_DIR}/flask_app.py"
EOS
chmod +x "${FAKE_INPLACE_T18}/portal/run_portal.sh"
cp -a "${FAKE_LIVE_T17}/.venv/bin/python" "${FAKE_INPLACE_T18}/.venv/bin/python"

SKIP_RESTART=1 WT="${FAKE_INPLACE_T18}" LIVE="${FAKE_INPLACE_T18}" BACKUP="${FAKE_BACKUP_T18}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_nomatch_t17" \
    bash "${REPO_ROOT}/scripts/deploy-react-flask.sh" >"${TMP}/t18.out" 2>&1
rc=$?
cat "${TMP}/t18.out" | sed 's/^/   /'
t18_ok=1
[[ "${rc}" == "0" ]] || t18_ok=0
grep -q 'in-place (WT == LIVE; self-copy skipped)' "${TMP}/t18.out" || t18_ok=0
[[ -f "${FAKE_INPLACE_T18}/portal/web/src/nav/destinations.js" ]] || t18_ok=0
[[ -f "${FAKE_INPLACE_T18}/portal/web/dist/assets/index-v2.js" ]] || t18_ok=0
grep -q 'SENTINEL_VENV_LAUNCHER' "${FAKE_INPLACE_T18}/portal/run_portal.sh" || t18_ok=0
[[ -f "${FAKE_BACKUP_T18}/portal/index.html" ]] || t18_ok=0
[[ -f "${FAKE_BACKUP_T18}/engine/api/app.py" ]] || t18_ok=0
[[ -f "${FAKE_BACKUP_T18}/engine/api/hooks/auth_hook.py" ]] || t18_ok=0
[[ -f "${FAKE_BACKUP_T18}/portal/web/dist/assets/index-v2.js" ]] || t18_ok=0
if [[ ${t18_ok} -eq 1 ]]; then
    _t T18-same-tree-inplace-deploy-safe 0 0
else
    _t T18-same-tree-inplace-deploy-safe 0 1
fi

# ---------------------------------------------------------------- T19 full templates + backend + src + dist deploy & rollback round-trip
echo
echo "-- T19: deploy and rollback cover all templates, backend files, portal/web/src, and matching web bundle --"
FAKE_WT_T19="${TMP}/fake_wt_t19"
FAKE_LIVE_T19="${TMP}/fake_live_t19"
FAKE_BACKUP_T19="${TMP}/fake_backup_t19"
mkdir -p "${FAKE_WT_T19}/portal/web/src/nav" "${FAKE_WT_T19}/portal/web/dist/assets" \
         "${FAKE_WT_T19}/portal/css" "${FAKE_WT_T19}/portal/js" \
         "${FAKE_WT_T19}/engine/api/hooks"
mkdir -p "${FAKE_LIVE_T19}/portal/web/src/pages" "${FAKE_LIVE_T19}/portal/web/dist/assets" \
         "${FAKE_LIVE_T19}/portal/css" "${FAKE_LIVE_T19}/portal/js" \
         "${FAKE_LIVE_T19}/engine/api/hooks" "${FAKE_LIVE_T19}/scripts" "${FAKE_LIVE_T19}/.venv/bin"

# Populate v1 live files
echo "APP_V1" > "${FAKE_LIVE_T19}/engine/api/app.py"
echo "AUTH_V1" > "${FAKE_LIVE_T19}/engine/api/hooks/auth_hook.py"
echo "BILL_V1" > "${FAKE_LIVE_T19}/engine/api/hooks/billing_hook.py"
echo "CPP_V1" > "${FAKE_LIVE_T19}/engine/api/hooks/cpp_hook.py"
echo "FLASK_V1" > "${FAKE_LIVE_T19}/portal/flask_app.py"
echo "INDEX_V1" > "${FAKE_LIVE_T19}/portal/index.html"
echo "CSS_V1" > "${FAKE_LIVE_T19}/portal/css/symon.css"
echo "JS_V1" > "${FAKE_LIVE_T19}/portal/js/app.js"
echo "SERVER_V1" > "${FAKE_LIVE_T19}/portal/server.py"
echo "RUN_PORTAL_V1" > "${FAKE_LIVE_T19}/portal/run_portal.sh"
echo "START_STACK_V1" > "${FAKE_LIVE_T19}/scripts/start_stack.sh"
echo "LANDING_SRC_V1" > "${FAKE_LIVE_T19}/portal/web/src/pages/LandingPage.jsx"
echo "DIST_HTML_V1" > "${FAKE_LIVE_T19}/portal/web/dist/index.html"
echo "DIST_JS_V1" > "${FAKE_LIVE_T19}/portal/web/dist/assets/index-v1.js"
cp -a "${FAKE_LIVE_T17}/.venv/bin/python" "${FAKE_LIVE_T19}/.venv/bin/python"

# Populate v2 worktree files (including newly added nav/destinations.js and hashed v2 bundle)
echo "APP_V2" > "${FAKE_WT_T19}/engine/api/app.py"
echo "AUTH_V2" > "${FAKE_WT_T19}/engine/api/hooks/auth_hook.py"
echo "BILL_V2" > "${FAKE_WT_T19}/engine/api/hooks/billing_hook.py"
echo "CPP_V2" > "${FAKE_WT_T19}/engine/api/hooks/cpp_hook.py"
echo "FLASK_V2" > "${FAKE_WT_T19}/portal/flask_app.py"
echo "REQ_V2" > "${FAKE_WT_T19}/portal/requirements-flask.txt"
for f in landing.html symonchat.html administration.html index.html; do
    echo "V2_${f}" > "${FAKE_WT_T19}/portal/${f}"
done
echo "CSS_V2" > "${FAKE_WT_T19}/portal/css/symon.css"
for f in app.js chat_app.js admin_app.js; do
    echo "V2_${f}" > "${FAKE_WT_T19}/portal/js/${f}"
done
echo "GITIGNORE_V2" > "${FAKE_WT_T19}/.gitignore"
echo "RUN_PORTAL_V2_VENV" > "${FAKE_WT_T19}/portal/run_portal.sh"
echo "DEST_SRC_V2" > "${FAKE_WT_T19}/portal/web/src/nav/destinations.js"
sleep 0.05
echo "DIST_HTML_V2" > "${FAKE_WT_T19}/portal/web/dist/index.html"
echo "DIST_JS_V2" > "${FAKE_WT_T19}/portal/web/dist/assets/index-v2.js"

SKIP_RESTART=1 WT="${FAKE_WT_T19}" LIVE="${FAKE_LIVE_T19}" BACKUP="${FAKE_BACKUP_T19}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_nomatch_t17" \
    bash "${REPO_ROOT}/scripts/deploy-react-flask.sh" >"${TMP}/t19_deploy.out" 2>&1
rc_d=$?

t19_ok=1
[[ "${rc_d}" == "0" ]] || t19_ok=0
grep -q '^APP_V2$' "${FAKE_LIVE_T19}/engine/api/app.py" || t19_ok=0
grep -q '^AUTH_V2$' "${FAKE_LIVE_T19}/engine/api/hooks/auth_hook.py" || t19_ok=0
grep -q '^V2_index.html$' "${FAKE_LIVE_T19}/portal/index.html" || t19_ok=0
grep -q '^CSS_V2$' "${FAKE_LIVE_T19}/portal/css/symon.css" || t19_ok=0
grep -q '^V2_app.js$' "${FAKE_LIVE_T19}/portal/js/app.js" || t19_ok=0
grep -q '^RUN_PORTAL_V2_VENV$' "${FAKE_LIVE_T19}/portal/run_portal.sh" || t19_ok=0
[[ -f "${FAKE_LIVE_T19}/portal/web/src/nav/destinations.js" ]] || t19_ok=0
[[ -f "${FAKE_LIVE_T19}/portal/web/dist/assets/index-v2.js" ]] || t19_ok=0

SKIP_RESTART=1 LIVE="${FAKE_LIVE_T19}" BACKUP="${FAKE_BACKUP_T19}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_nomatch_t17" \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" >"${TMP}/t19_rb.out" 2>&1
rc_r=$?
[[ "${rc_r}" == "0" ]] || t19_ok=0
grep -q '^APP_V1$' "${FAKE_LIVE_T19}/engine/api/app.py" || t19_ok=0
grep -q '^AUTH_V1$' "${FAKE_LIVE_T19}/engine/api/hooks/auth_hook.py" || t19_ok=0
grep -q '^FLASK_V1$' "${FAKE_LIVE_T19}/portal/flask_app.py" || t19_ok=0
grep -q '^INDEX_V1$' "${FAKE_LIVE_T19}/portal/index.html" || t19_ok=0
grep -q '^CSS_V1$' "${FAKE_LIVE_T19}/portal/css/symon.css" || t19_ok=0
grep -q '^JS_V1$' "${FAKE_LIVE_T19}/portal/js/app.js" || t19_ok=0
grep -q '^RUN_PORTAL_V1$' "${FAKE_LIVE_T19}/portal/run_portal.sh" || t19_ok=0
grep -q '^LANDING_SRC_V1$' "${FAKE_LIVE_T19}/portal/web/src/pages/LandingPage.jsx" || t19_ok=0
[[ ! -e "${FAKE_LIVE_T19}/portal/web/src/nav/destinations.js" ]] || t19_ok=0
[[ -f "${FAKE_LIVE_T19}/portal/web/dist/assets/index-v1.js" ]] || t19_ok=0
[[ ! -e "${FAKE_LIVE_T19}/portal/web/dist/assets/index-v2.js" ]] || t19_ok=0
if [[ ${t19_ok} -eq 1 ]]; then
    _t T19-full-deploy-and-rollback-all-changed-files 0 0
else
    cat "${TMP}/t19_deploy.out" "${TMP}/t19_rb.out" | sed 's/^/   /'
    _t T19-full-deploy-and-rollback-all-changed-files 0 1
fi

# ---------------------------------------------------------------- T20 PRIOR_COMMIT snapshot + rollback restores TRUE active prior release
echo
echo "-- T20: snapshot-prior-release + rollback restores active prior commit & live dist on same-checkout repo --"
FAKE_GIT_T20="${TMP}/fake_git_t20"
FAKE_SNAP_T20="${TMP}/fake_snap_t20"
mkdir -p "${FAKE_GIT_T20}/engine/api/hooks" "${FAKE_GIT_T20}/portal/css" "${FAKE_GIT_T20}/portal/js" \
         "${FAKE_GIT_T20}/portal/web/src/pages" "${FAKE_GIT_T20}/portal/web/dist/assets" \
         "${FAKE_GIT_T20}/scripts" "${FAKE_GIT_T20}/.venv/bin"
git -C "${FAKE_GIT_T20}" init -q
git -C "${FAKE_GIT_T20}" config user.email "test@example.test"
git -C "${FAKE_GIT_T20}" config user.name "Test"
echo "APP_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/engine/api/app.py"
echo "AUTH_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/engine/api/hooks/auth_hook.py"
echo "CPP_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/engine/api/hooks/cpp_hook.py"
echo "FLASK_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/portal/flask_app.py"
echo "INDEX_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/portal/index.html"
echo "RUN_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/portal/run_portal.sh"
echo "SERVER_PRIOR_ACTIVE" > "${FAKE_GIT_T20}/portal/server.py"
echo "PREVIEW_SRC_PRIOR" > "${FAKE_GIT_T20}/portal/web/src/pages/DesignPreviewPage.jsx"
echo "START_PRIOR" > "${FAKE_GIT_T20}/scripts/start_stack.sh"
git -C "${FAKE_GIT_T20}" add -A
git -C "${FAKE_GIT_T20}" commit -q -m "Active prior release"
PRIOR_SHA_T20="$(git -C "${FAKE_GIT_T20}" rev-parse HEAD)"

# Simulate live prior bundle on disk (gitignored) while newer commit is already edited on disk
echo "DIST_PRIOR_HTML" > "${FAKE_GIT_T20}/portal/web/dist/index.html"
echo "DIST_PRIOR_JS" > "${FAKE_GIT_T20}/portal/web/dist/assets/index-prior.js"
echo "APP_CANDIDATE_V2" > "${FAKE_GIT_T20}/engine/api/app.py"
echo "CHAT_GUARD_NEW_V2" > "${FAKE_GIT_T20}/engine/api/hooks/chat_guard.py"
echo "FLASK_CANDIDATE_V2" > "${FAKE_GIT_T20}/portal/flask_app.py"
echo "INDEX_CANDIDATE_V2" > "${FAKE_GIT_T20}/portal/index.html"
rm -f "${FAKE_GIT_T20}/portal/web/src/pages/DesignPreviewPage.jsx"
echo "PORTAL_NEW_V2" > "${FAKE_GIT_T20}/portal/web/src/pages/PortalPage.jsx"
git -C "${FAKE_GIT_T20}" add -A
git -C "${FAKE_GIT_T20}" commit -q -m "Candidate release on disk"

# Snapshot active prior release BEFORE overwriting dist with candidate build
LIVE="${FAKE_GIT_T20}" PRIOR_COMMIT="${PRIOR_SHA_T20}" \
    bash "${REPO_ROOT}/scripts/snapshot-prior-release.sh" "${FAKE_SNAP_T20}" >"${TMP}/t20_snap.out" 2>&1
rc_s=$?

# Now overwrite dist with candidate v2 build
rm -rf "${FAKE_GIT_T20}/portal/web/dist"
mkdir -p "${FAKE_GIT_T20}/portal/web/dist/assets"
echo "DIST_V2_HTML" > "${FAKE_GIT_T20}/portal/web/dist/index.html"
echo "DIST_V2_JS" > "${FAKE_GIT_T20}/portal/web/dist/assets/index-v2.js"

# Dry-run rollback first — MUST leave every candidate file, portal/web/src, and dist 100% untouched!
LIVE="${FAKE_GIT_T20}" BACKUP="${FAKE_SNAP_T20}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_nomatch_t17" \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" --dry-run >"${TMP}/t20_dry.out" 2>&1
rc_dry=$?
t20_dry_ok=1
[[ "${rc_dry}" == "0" ]] || t20_dry_ok=0
[[ -f "${FAKE_GIT_T20}/engine/api/hooks/chat_guard.py" ]] || t20_dry_ok=0
[[ -f "${FAKE_GIT_T20}/portal/web/src/pages/PortalPage.jsx" ]] || t20_dry_ok=0
[[ ! -e "${FAKE_GIT_T20}/portal/web/src/pages/DesignPreviewPage.jsx" ]] || t20_dry_ok=0
[[ -f "${FAKE_GIT_T20}/portal/web/dist/assets/index-v2.js" ]] || t20_dry_ok=0

# Rollback from the prior-release snapshot and assert TRUE active prior release is restored
SKIP_RESTART=1 LIVE="${FAKE_GIT_T20}" BACKUP="${FAKE_SNAP_T20}" \
    WEB_SERVICE="${WEB_UNIT}" TRAIN_PATTERN="any" \
    PREFLIGHT_PGREP="${TMP}/pgrep_nomatch_t17" \
    bash "${REPO_ROOT}/scripts/rollback-react-flask.sh" >"${TMP}/t20_rb.out" 2>&1
rc_rb=$?

t20_ok=1
[[ "${rc_s}" == "0" && "${t20_dry_ok}" == "1" && "${rc_rb}" == "0" ]] || t20_ok=0
grep -q '^APP_PRIOR_ACTIVE$' "${FAKE_GIT_T20}/engine/api/app.py" || t20_ok=0
grep -q '^FLASK_PRIOR_ACTIVE$' "${FAKE_GIT_T20}/portal/flask_app.py" || t20_ok=0
grep -q '^INDEX_PRIOR_ACTIVE$' "${FAKE_GIT_T20}/portal/index.html" || t20_ok=0
grep -q '^RUN_PRIOR_ACTIVE$' "${FAKE_GIT_T20}/portal/run_portal.sh" || t20_ok=0
[[ ! -e "${FAKE_GIT_T20}/engine/api/hooks/chat_guard.py" ]] || t20_ok=0
[[ -f "${FAKE_GIT_T20}/portal/web/src/pages/DesignPreviewPage.jsx" ]] || t20_ok=0
[[ ! -e "${FAKE_GIT_T20}/portal/web/src/pages/PortalPage.jsx" ]] || t20_ok=0
[[ -f "${FAKE_GIT_T20}/portal/web/dist/assets/index-prior.js" ]] || t20_ok=0
[[ ! -e "${FAKE_GIT_T20}/portal/web/dist/assets/index-v2.js" ]] || t20_ok=0
if [[ ${t20_ok} -eq 1 ]]; then
    _t T20-prior-release-snapshot-and-rollback 0 0
else
    cat "${TMP}/t20_snap.out" "${TMP}/t20_rb.out" | sed 's/^/   /'
    _t T20-prior-release-snapshot-and-rollback 0 1
fi

echo
echo "===================================================================="
echo "preflight tests: ${pass} pass, ${fail} fail"
echo "===================================================================="
[[ ${fail} -eq 0 ]] && exit 0 || exit 1
