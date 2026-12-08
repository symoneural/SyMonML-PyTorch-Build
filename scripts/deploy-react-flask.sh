#!/usr/bin/env bash
# scripts/deploy-react-flask.sh
#
# Deploy the React + Flask portal build from this repo to the live SymonStack
# checkout WITHOUT touching training files or restarting a web service that
# would reap an in-cgroup trainer.
#
# Usage (defaults suit this repo's layout):
#   bash scripts/deploy-react-flask.sh                         # deploy with defaults
#   bash scripts/deploy-react-flask.sh --help                  # usage
#
# Env overrides:
#   WT                 = source worktree (default: this script's repo root)
#   LIVE               = live checkout (default: /home/google/SymonStack)
#   BACKUP             = backup target  (default: $WT/.deploy-backup/<timestamp>)
#   WEB_SERVICE        = user systemd unit to restart (default: symonstack)
#   TRAIN_PATTERN      = pgrep -f pattern for the trainer  (default: train_bin.py)
#   SKIP_RESTART=1     = stage all file changes but do not restart (for dry runs)
#
# The script:
#   1. Preflights source/live file presence AND training isolation.
#   2. Copies files out of $WT and into $LIVE (plain cp -a; no git on live).
#   3. Switches portal/run_portal.sh to launch flask_app.py.
#   4. Smoke-tests `import flask_app`.
#   5. Restarts $WEB_SERVICE and verifies health, guest routes, React entry.
#   6. Reports trainer still running under its original PID.
#
# ROLLBACK: scripts/rollback-react-flask.sh with the same BACKUP path.

set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
# shellcheck source=lib/preflight.sh
source "${REPO_ROOT}/scripts/lib/preflight.sh"

WT="${WT:-${REPO_ROOT}}"
LIVE="${LIVE:-/home/google/SymonStack}"
# BACKUP defaults to a timestamped dir under the WORKTREE so the repo has a
# local, discoverable copy. Override to use an external path if you prefer.
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP="${BACKUP:-${WT}/.deploy-backup/${STAMP}}"
WEB_SERVICE="${WEB_SERVICE:-symonstack}"
TRAIN_PATTERN="${TRAIN_PATTERN:-train_bin.py}"
SKIP_RESTART="${SKIP_RESTART:-0}"

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
    sed -n '2,32p' "${SELF}"
    exit 0
fi

echo "== deploy-react-flask @ ${STAMP} =="
echo "   source  : ${WT}"
echo "   target  : ${LIVE}"
echo "   backup  : ${BACKUP}"
echo "   service : ${WEB_SERVICE}  (user)"
echo "   trainer : pattern '${TRAIN_PATTERN}'"

# ---------- Preflight ----------
echo "-- Preflight --"
check_source_files "${WT}" "${LIVE}" || exit 11
check_trainer_isolation "${TRAIN_PATTERN}" "${WEB_SERVICE}.service" || exit 12

TRAIN_PID_PRE=$(pgrep -f "${TRAIN_PATTERN}" 2>/dev/null | head -1 || true)
PRE_STEP=$(tail -1 "${LIVE}/SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log" 2>/dev/null \
    | grep -oE 'step [0-9]+/[0-9]+' | head -1 || echo "unknown")
echo "   trainer PID baseline=${TRAIN_PID_PRE:-none} ${PRE_STEP}"

mkdir -p "${BACKUP}"

# ---------- Backup originals ----------
echo "-- Backup --"
for f in portal/landing.html portal/symonchat.html portal/administration.html portal/index.html \
         portal/css/symon.css portal/js/app.js portal/js/chat_app.js portal/js/admin_app.js \
         portal/server.py portal/run_portal.sh \
         engine/api/app.py \
         engine/api/hooks/auth_hook.py engine/api/hooks/billing_hook.py engine/api/hooks/cpp_hook.py \
         start_stack.sh .gitignore; do
    dest="${BACKUP}/${f}"
    if [[ -f "${LIVE}/${f}" ]]; then
        mkdir -p "$(dirname "${dest}")"
        [[ -f "${dest}" ]] || cp -a "${LIVE}/${f}" "${dest}"
    fi
done
echo "   backup complete in ${BACKUP}"

# ---------- Copy files ----------
echo "-- Copying files --"
cp -a "${WT}/portal/flask_app.py"           "${LIVE}/portal/flask_app.py"
cp -a "${WT}/portal/requirements-flask.txt" "${LIVE}/portal/requirements-flask.txt"

mkdir -p "${LIVE}/portal/web"
for sub in index.html package.json pnpm-lock.yaml vite.config.js src dist; do
    if [[ -e "${WT}/portal/web/${sub}" ]]; then
        rm -rf "${LIVE}/portal/web/${sub}"
        cp -a "${WT}/portal/web/${sub}" "${LIVE}/portal/web/${sub}"
    fi
done

cp -a "${WT}/engine/api/app.py"                "${LIVE}/engine/api/app.py"
cp -a "${WT}/engine/api/hooks/auth_hook.py"    "${LIVE}/engine/api/hooks/auth_hook.py"
cp -a "${WT}/engine/api/hooks/billing_hook.py" "${LIVE}/engine/api/hooks/billing_hook.py"
cp -a "${WT}/engine/api/hooks/cpp_hook.py"     "${LIVE}/engine/api/hooks/cpp_hook.py"

cp -a "${WT}/portal/landing.html"        "${LIVE}/portal/landing.html"
cp -a "${WT}/portal/symonchat.html"      "${LIVE}/portal/symonchat.html"
cp -a "${WT}/portal/administration.html" "${LIVE}/portal/administration.html"
cp -a "${WT}/portal/index.html"          "${LIVE}/portal/index.html"
cp -a "${WT}/portal/css/symon.css"       "${LIVE}/portal/css/symon.css"
cp -a "${WT}/portal/js/app.js"           "${LIVE}/portal/js/app.js"
cp -a "${WT}/portal/js/chat_app.js"      "${LIVE}/portal/js/chat_app.js"
cp -a "${WT}/portal/js/admin_app.js"     "${LIVE}/portal/js/admin_app.js"

cp -a "${WT}/.gitignore" "${LIVE}/.gitignore"

# ---------- Switch run_portal.sh ----------
echo "-- Switching portal launcher to flask_app.py --"
cat > "${LIVE}/portal/run_portal.sh" <<'LAUNCHER'
#!/usr/bin/env bash
# Launches the React + Flask + Waitress portal on portal/PORT (8000).
# The vanilla server.py remains on disk as the rollback target.
set -euo pipefail
PORTAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PORTAL_PORT="$(tr -d '[:space:]' < "${PORTAL_DIR}/PORT")"
export PORTAL_HOST="${PORTAL_HOST:-127.0.0.1}"
export PORTAL_API_UPSTREAM="${PORTAL_API_UPSTREAM:-http://127.0.0.1:9100}"
export PORTAL_MCP_UPSTREAM="${PORTAL_MCP_UPSTREAM:-http://127.0.0.1:9300}"
exec python3 -u "${PORTAL_DIR}/flask_app.py"
LAUNCHER
chmod +x "${LIVE}/portal/run_portal.sh"

# ---------- Import smoke test ----------
echo "-- Import smoke test --"
"${LIVE}/.venv/bin/python" -c "
import sys
sys.path.insert(0, '${LIVE}/portal')
import flask_app
assert hasattr(flask_app, 'app'), 'flask_app.app missing'
print('   flask_app imports OK; %d url rules' % len(flask_app.app.url_map._rules))
"

if [[ "${SKIP_RESTART}" == "1" ]]; then
    echo "-- SKIP_RESTART=1: stopping before service restart --"
    echo "== staged OK; files in place at ${LIVE}, not yet live =="
    exit 0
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

GUEST_ROUTES=$(curl -sS --max-time 5 http://127.0.0.1:9100/openapi.json \
    | python3 -c 'import sys,json; d=json.load(sys.stdin); print(len([p for p in d.get("paths",{}) if "guest" in p]))')
if [[ "${GUEST_ROUTES}" != "2" ]]; then
    echo "FATAL: engine has ${GUEST_ROUTES} guest routes (expected 2); roll back NOW."
    exit 22
fi
echo "   engine exposes ${GUEST_ROUTES} guest routes"

if ! curl -sS --max-time 5 http://127.0.0.1:8000/ | head -c 500 | grep -q 'id="root"'; then
    echo "FATAL: / does not look like the React entry; roll back NOW."
    exit 23
fi
echo "   / serves React entry"

POST_STEP=$(tail -1 "${LIVE}/SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log" 2>/dev/null \
    | grep -oE 'step [0-9]+/[0-9]+' | head -1 || echo "unknown")
check_training_still_running "${TRAIN_PATTERN}" "${TRAIN_PID_PRE:-}" || true
echo "   trainer was ${PRE_STEP}, now ${POST_STEP}"

echo "== deploy OK =="
echo "   backup  : ${BACKUP}"
echo "   rollback: bash ${REPO_ROOT}/scripts/rollback-react-flask.sh BACKUP=${BACKUP}"
