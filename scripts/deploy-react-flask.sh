#!/usr/bin/env bash
# scripts/deploy-react-flask.sh
#
# Deploy the React + Flask + Engine release from this repo to the target SymonStack
# checkout using the single canonical manifest (shared/release_manifest.py) WITHOUT
# touching runtime data (engine/api/data, engine/app/data, training, MinIO) or
# restarting a web service that would reap an in-cgroup trainer.
#
# Usage:
#   bash scripts/deploy-react-flask.sh                 # normal deploy
#   bash scripts/deploy-react-flask.sh --dry-run       # genuinely no-write
#   SKIP_RESTART=1 bash scripts/deploy-react-flask.sh  # stages backup + files; skips systemctl restart
#   bash scripts/deploy-react-flask.sh --help
#
# Env overrides:
#   WT                         = source worktree (default: this script's repo root)
#   LIVE                       = target checkout (default: /home/google/SymonStack)
#   BACKUP                     = backup target (default: $WT/.deploy-backup/<ts>)
#   WEB_SERVICE                = user systemd unit to restart (default: symonstack)
#   TRAIN_PATTERN              = pgrep -f pattern for the trainer (default: train_bin.py)
#   SKIP_RESTART=1             = write backup + files; do NOT restart systemd service
#   SYMON_FORBID_LIVE_ROOT=1   = hard guard refusing LIVE/BACKUP inside /home/google/SymonStack
#   SYMON_RELEASE_ALLOWED_ROOT = hard guard confining LIVE/BACKUP inside this directory
#   SYMON_DEPLOY_FAIL_AFTER_N  = test-only partial failure injection (requires BOTH guards above)
#
# ROLLBACK: BACKUP=<path> bash scripts/rollback-react-flask.sh

set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
# shellcheck source=lib/preflight.sh
source "${REPO_ROOT}/scripts/lib/preflight.sh"

MANIFEST_TOOL="${REPO_ROOT}/scripts/release_manifest_tool.py"
PYTHON_TOOL="${SYMON_RELEASE_PYTHON:-$(command -v python3)}"

DRY_RUN=0
for arg in "$@"; do
    case "${arg}" in
        --dry-run) DRY_RUN=1 ;;
        --help|-h) sed -n '2,28p' "${SELF}"; exit 0 ;;
    esac
done

WT="${WT:-${REPO_ROOT}}"
LIVE="${LIVE:-/home/google/SymonStack}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP="${BACKUP:-${WT}/.deploy-backup/${STAMP}}"
WEB_SERVICE="${WEB_SERVICE:-symonstack}"
TRAIN_PATTERN="${TRAIN_PATTERN:-train_bin.py}"
SKIP_RESTART="${SKIP_RESTART:-0}"

WT_REAL="$(cd "${WT}" 2>/dev/null && pwd -P || echo "${WT}")"
LIVE_REAL="$(cd "${LIVE}" 2>/dev/null && pwd -P || echo "${LIVE}")"
SAME_TREE=0
if [[ "${WT_REAL}" == "${LIVE_REAL}" ]]; then
    SAME_TREE=1
fi

echo "== deploy-react-flask @ ${STAMP} =="
echo "   source   : ${WT}"
echo "   target   : ${LIVE}"
echo "   mode     : $([[ ${SAME_TREE} -eq 1 ]] && echo 'in-place (WT == LIVE; self-copy skipped)' || echo 'worktree -> live')"
echo "   backup   : ${BACKUP}"
echo "   service  : ${WEB_SERVICE}  (user)"
echo "   trainer  : pattern '${TRAIN_PATTERN}'"
if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "   --dry-run: no files will be written, no service will be restarted"
fi
if [[ "${SKIP_RESTART}" == "1" && ${DRY_RUN} -eq 0 ]]; then
    echo "   SKIP_RESTART=1 : files WILL be written; service will not be restarted"
fi

# ---------- Preflight (strictly before any disk write) ----------
echo "-- Preflight --"
check_source_files "${WT}" "${LIVE}" || exit 11

# Dist-freshness guard: refuse if built React bundle is missing or older than portal/web/src.
if [[ ! -f "${WT}/portal/web/dist/index.html" ]]; then
    echo "FATAL: ${WT}/portal/web/dist/index.html missing — run (cd portal/web && pnpm install && pnpm build) first."
    exit 13
fi
if [[ -d "${WT}/portal/web/src" ]]; then
    if find "${WT}/portal/web/src" -type f -newer "${WT}/portal/web/dist/index.html" 2>/dev/null | grep -q .; then
        echo "FATAL: portal/web/src is newer than portal/web/dist/index.html — rebuild before deploy."
        echo "       (cd ${WT}/portal/web && pnpm install && pnpm build)"
        exit 14
    fi
fi

if ! capture_and_validate_trainer_baseline "${TRAIN_PATTERN}" "${WEB_SERVICE}.service"; then
    echo "FATAL: trainer baseline could not be captured and validated (see above)."
    echo "       deploy exited before any file write and before any service restart."
    exit 10
fi
TRAIN_PIDS_PRE=("${BASELINE_PIDS[@]}")
PRE_STEP=$(tail -1 "${LIVE}/training/symon-322m-instruct/pretrain/runs/fineweb_322m.log" 2>/dev/null \
    | grep -oE 'step [0-9]+/[0-9]+' | head -1 || echo "unknown")
echo "   training log tail: ${PRE_STEP}"

# Validate target paths and compute unified manifest plan BEFORE writing anything.
PLAN_JSON="$("${PYTHON_TOOL}" "${MANIFEST_TOOL}" plan --wt "${WT}" --live "${LIVE}")" || {
    echo "FATAL: unified release manifest plan/path-guard failed; nothing written." >&2
    exit 42
}

if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "-- Dry run plan (unified manifest) --"
    echo "   would create backup dir : ${BACKUP}"
    "${PYTHON_TOOL}" -c '
import json, sys
p = json.loads(sys.stdin.read())
c = p["counts"]
print("   managed code files (wt=%d, live=%d)" % (c["wt_code_files"], c["live_code_files"]))
print("   diff: +%d added, ~%d replaced, -%d removed, =%d unchanged" % (c["added"], c["replaced"], c["removed"], c["unchanged"]))
print("   web dist files: wt=%d, live=%d" % (c["wt_dist_files"], c["live_dist_files"]))
print("   runtime exclusions: %s" % (", ".join(p["runtime_exclusions"]),))
' <<<"${PLAN_JSON}"
    if [[ "${SKIP_RESTART}" != "1" ]]; then
        echo "   would restart ${WEB_SERVICE}.service"
    fi
    echo "== dry-run complete; nothing written =="
    exit 0
fi

# ---------- Backup (unified manifest) ----------
echo "-- Backup --"
if [[ -n "${PRIOR_COMMIT:-}" ]]; then
    LIVE="${LIVE}" PRIOR_COMMIT="${PRIOR_COMMIT}" bash "${REPO_ROOT}/scripts/snapshot-prior-release.sh" "${BACKUP}"
else
    "${PYTHON_TOOL}" "${MANIFEST_TOOL}" snapshot-live --wt "${WT}" --live "${LIVE}" --backup "${BACKUP}"
    echo "   backup complete in ${BACKUP}"
fi

# ---------- Apply candidate files (unified manifest) ----------
if [[ ${SAME_TREE} -eq 1 ]]; then
    echo "-- In-place checkout (WT == LIVE): files already in place; skipping self-copy --"
else
    echo "-- Applying candidate files --"
    "${PYTHON_TOOL}" "${MANIFEST_TOOL}" apply --wt "${WT}" --live "${LIVE}"
fi

# ---------- Ensure .venv-aware portal launcher ----------
echo "-- Ensuring .venv-aware portal launcher (portal/run_portal.sh) --"
if [[ ${SAME_TREE} -eq 1 && -x "${LIVE}/portal/run_portal.sh" ]]; then
    echo "   preserved existing ${LIVE}/portal/run_portal.sh"
elif [[ ${SAME_TREE} -eq 0 && -f "${WT}/portal/run_portal.sh" ]]; then
    cp -a "${WT}/portal/run_portal.sh" "${LIVE}/portal/run_portal.sh"
    chmod +x "${LIVE}/portal/run_portal.sh"
else
    cat > "${LIVE}/portal/run_portal.sh" <<'LAUNCHER'
#!/usr/bin/env bash
# Launches the React + Flask + Waitress portal on portal/PORT (8000).
set -euo pipefail
PORTAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${PORTAL_DIR}/.." && pwd)"
export PORTAL_PORT="$(tr -d '[:space:]' < "${PORTAL_DIR}/PORT")"
export PORTAL_HOST="${PORTAL_HOST:-127.0.0.1}"
if [[ -x "${PORTAL_DIR}/.venv/bin/python" ]]; then
    PY="${PORTAL_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
else
    PY="$(command -v python3)"
fi
if [[ ! -f "${PORTAL_DIR}/web/dist/index.html" ]]; then
    echo "FATAL: ${PORTAL_DIR}/web/dist/index.html is missing — run 'make build-web' first." >&2
    exit 1
fi
exec "${PY}" -u "${PORTAL_DIR}/flask_app.py"
LAUNCHER
    chmod +x "${LIVE}/portal/run_portal.sh"
fi

# ---------- Import smoke test ----------
echo "-- Import smoke test --"
SMOKE_PY="${PYTHON_TOOL}"
if [[ -x "${LIVE}/.venv/bin/python" ]]; then
    SMOKE_PY="${LIVE}/.venv/bin/python"
elif [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    SMOKE_PY="${REPO_ROOT}/.venv/bin/python"
fi
"${SMOKE_PY}" -c "
import sys
sys.path.insert(0, '${LIVE}/portal')
import flask_app
assert hasattr(flask_app, 'app'), 'flask_app.app missing'
print('   flask_app imports OK; %d url rules' % len(flask_app.app.url_map._rules))
"

if [[ "${SKIP_RESTART}" == "1" ]]; then
    echo "-- SKIP_RESTART=1: files are STAGED on disk; service was NOT restarted --"
    echo "   NOTE: this is NOT a dry run. Backup is at ${BACKUP}; files are in place."
    echo "   Finalize with:   systemctl --user restart ${WEB_SERVICE}"
    echo "   Rollback with:   BACKUP=${BACKUP} bash ${REPO_ROOT}/scripts/rollback-react-flask.sh"
    exit 0
fi

# ---------- Pre-restart recheck (fail-closed) ----------
echo "-- Pre-restart recheck --"
if ! verify_trainers_unchanged_or_fail "${TRAIN_PATTERN}" "${WEB_SERVICE}.service" \
        "${TRAIN_PIDS_PRE[*]}"; then
    echo "FATAL: pre-restart trainer recheck refused; NOT restarting ${WEB_SERVICE}.service."
    echo "       files are STAGED at ${LIVE} but the service was not touched."
    echo "       to roll the files back:"
    echo "         BACKUP=${BACKUP} bash ${REPO_ROOT}/scripts/rollback-react-flask.sh"
    exit 25
fi

# ---------- Restart service ----------
echo "-- Restarting ${WEB_SERVICE}.service --"
systemctl --user restart "${WEB_SERVICE}"
sleep 4

# ---------- Post-deploy verification ----------
echo "-- Post-deploy verification --"
if ! curl -sS --max-time 8 -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health | grep -q 200; then
    echo "FATAL: portal /health did not return 200 after restart; roll back NOW."
    exit 21
fi
echo "   /health 200 OK"

GUEST_ROUTES=$(curl -sS --max-time 5 http://127.0.0.1:8000/openapi.json \
    | "${PYTHON_TOOL}" -c 'import sys,json; d=json.load(sys.stdin); print(len([p for p in d.get("paths",{}) if "guest" in p]))')
if [[ "${GUEST_ROUTES}" != "0" ]]; then
    echo "FATAL: engine still exposes ${GUEST_ROUTES} guest routes (expected 0); roll back NOW."
    exit 22
fi
echo "   engine exposes ${GUEST_ROUTES} guest routes (guest trial removed)"

ANON_CHAT_CODE=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' -X POST \
    -H 'Content-Type: application/json' \
    -d '{"messages":[{"role":"user","content":"Hello"}],"stream":false}' \
    http://127.0.0.1:8000/v1/chat/completions)
if [[ "${ANON_CHAT_CODE}" != "401" ]]; then
    echo "FATAL: anonymous /v1/chat/completions returned ${ANON_CHAT_CODE} (expected 401); roll back NOW."
    exit 22
fi
echo "   anonymous chat refused (401)"

if ! curl -sS --max-time 5 http://127.0.0.1:8000/ | head -c 4096 | grep -q 'id="root"'; then
    echo "FATAL: / does not look like the React entry; roll back NOW."
    exit 23
fi
echo "   / serves React entry"

for nav_path in /architecture/ /gallery/ /pricing/ /calculate/ /symonchat/ /administration/; do
    nav_code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8000${nav_path}")
    if [[ "${nav_code}" != "200" ]]; then
        echo "FATAL: ${nav_path} returned ${nav_code} (expected 200); roll back NOW."
        exit 23
    fi
done
for redir_path in /ravencalc /ravencalc/ /calculate; do
    rc_code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8000${redir_path}")
    if [[ "${rc_code}" != "301" ]]; then
        echo "FATAL: ${redir_path} returned ${rc_code} (expected 301 redirect to /calculate/); roll back NOW."
        exit 23
    fi
done
dp_code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8000/design-preview")
if [[ "${dp_code}" != "301" ]]; then
    echo "FATAL: /design-preview returned ${dp_code} (expected 301 redirect to /); roll back NOW."
    exit 23
fi
for admin_api in /api/admin/minio/checkpoints /api/admin/readiness; do
    api_code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8000${admin_api}")
    if [[ "${api_code}" != "401" ]]; then
        echo "FATAL: unauthenticated ${admin_api} returned ${api_code} (expected 401); roll back NOW."
        exit 23
    fi
done
echo "   canonical routes (200), /ravencalc & /calculate redirects (301), and admin API gates (401) verified"

if ! check_expected_trainers_alive "${TRAIN_PIDS_PRE[@]}"; then
    echo "FATAL: one or more baseline trainer pid(s) disappeared across the restart."
    echo "       deploy MUST NOT report success; running rollback is strongly advised."
    exit 24
fi

POST_STEP=$(tail -1 "${LIVE}/training/symon-322m-instruct/pretrain/runs/fineweb_322m.log" 2>/dev/null \
    | grep -oE 'step [0-9]+/[0-9]+' | head -1 || echo "unknown")
echo "   trainer was ${PRE_STEP}, now ${POST_STEP}"

echo "== deploy OK =="
echo "   backup  : ${BACKUP}"
echo "   rollback: BACKUP=${BACKUP} bash ${REPO_ROOT}/scripts/rollback-react-flask.sh"
