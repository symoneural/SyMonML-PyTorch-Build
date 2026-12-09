#!/usr/bin/env bash
# scripts/deploy-react-flask.sh
#
# Deploy the React + Flask portal build from this repo to the live SymonStack
# checkout WITHOUT touching training files or restarting a web service that
# would reap an in-cgroup trainer.
#
# Usage:
#   bash scripts/deploy-react-flask.sh                 # normal deploy
#   bash scripts/deploy-react-flask.sh --dry-run       # genuinely no-write
#   SKIP_RESTART=1 bash scripts/deploy-react-flask.sh  # STAGES files (still
#                                                      # writes!) and skips
#                                                      # the systemctl restart
#   bash scripts/deploy-react-flask.sh --help
#
# Env overrides (all optional):
#   WT              = source worktree  (default: this script's repo root)
#   LIVE            = live checkout    (default: /home/google/SymonStack)
#   BACKUP          = backup target    (default: $WT/.deploy-backup/<ts>)
#   WEB_SERVICE     = user systemd unit to restart (default: symonstack)
#   TRAIN_PATTERN   = pgrep -f pattern for the trainer (default: train_bin.py)
#   SKIP_RESTART=1  = write files but do NOT restart (see warning below)
#
# Flags:
#   --dry-run   : print what would change; write NOTHING; do NOT restart
#
# IMPORTANT distinction:
#   --dry-run       : touches no filesystem state at all
#   SKIP_RESTART=1  : fully writes the backup AND the new files; only the
#                     systemctl restart is skipped. Use this to stage a
#                     deploy that a human will finalize with a manual
#                     restart. It is NOT a dry run.
#
# Preflight (before any write):
#   1. Source files present on both sides.
#   2. Trainer isolation: every pgrep -f TRAIN_PATTERN hit must live in a
#      cgroup whose string does NOT contain WEB_SERVICE.service.
#      Discovery failure, unreadable cgroup, or any hit in the web service's
#      cgroup is a hard refusal.
#
# Post-restart verification:
#   /health 200, 2 guest routes exposed, / serves React, AND every baseline
#   trainer pid captured pre-restart is still alive. A missing trainer is a
#   TRAINER_LOST failure — deploy exits non-zero (rollback indicated).
#
# ROLLBACK: scripts/rollback-react-flask.sh BACKUP=<path>

set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
# shellcheck source=lib/preflight.sh
source "${REPO_ROOT}/scripts/lib/preflight.sh"

DRY_RUN=0
for arg in "$@"; do
    case "${arg}" in
        --dry-run) DRY_RUN=1 ;;
        --help|-h) sed -n '2,38p' "${SELF}"; exit 0 ;;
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

# ---------- Preflight ----------
# Two checks, strictly before any disk write:
#   1. Source files present on both sides.
#   2. Capture-and-validate the trainer baseline in ONE step. An empty
#      baseline is accepted only when discovery EXPLICITLY returned no
#      matches. A pgrep error here exits BEFORE the backup directory is
#      created or any file is written.
echo "-- Preflight --"
check_source_files "${WT}" "${LIVE}" || exit 11
# Dist-freshness guard: refuse if the built React bundle is older than any
# source file under portal/web/src/. Otherwise a forgotten `pnpm build` ships
# stale assets while the committed `src/` already has new behavior, and the
# live site looks wrong in a way that only shows up after deploy.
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
PRE_STEP=$(tail -1 "${LIVE}/SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log" 2>/dev/null \
    | grep -oE 'step [0-9]+/[0-9]+' | head -1 || echo "unknown")
echo "   training log tail: ${PRE_STEP}"

# ---------- Plan the file set (used by both dry-run and the real deploy) ----------
NEW_FILES=(
    portal/flask_app.py
    portal/requirements-flask.txt
)
UPDATED_FILES=(
    engine/api/app.py
    engine/api/hooks/auth_hook.py
    engine/api/hooks/billing_hook.py
    engine/api/hooks/chat_guard.py
    engine/api/hooks/connector_hook.py
    engine/api/hooks/cpp_hook.py
    engine/api/hooks/model_hook.py
    portal/landing.html portal/symonchat.html portal/administration.html portal/index.html
    portal/css/symon.css
    portal/js/app.js portal/js/chat_app.js portal/js/admin_app.js
    .gitignore
)
WEB_SUBDIRS=(index.html package.json pnpm-lock.yaml vite.config.js src dist)

if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "-- Dry run plan --"
    echo "   would create backup dir : ${BACKUP}"
    echo "   would back up portal/run_portal.sh (launcher) + current portal/web/dist (React bundle)"
    for f in portal/landing.html portal/symonchat.html portal/administration.html portal/index.html \
             portal/css/symon.css portal/js/app.js portal/js/chat_app.js portal/js/admin_app.js \
             portal/server.py portal/run_portal.sh \
             "${UPDATED_FILES[@]}"; do
        if [[ -f "${LIVE}/${f}" ]]; then
            echo "   would back up: ${f}"
        fi
    done
    echo "   would write NEW: ${NEW_FILES[*]}"
    echo "   would write UPDATED: ${UPDATED_FILES[*]}"
    if [[ ${SAME_TREE} -eq 1 ]]; then
        echo "   in-place mode: self-copy and portal/web rm-rf skipped; existing .venv-aware portal/run_portal.sh preserved"
    else
        echo "   would copy portal/web subtrees: ${WEB_SUBDIRS[*]}"
        echo "   would sync portal/run_portal.sh (.venv-aware Flask launcher)"
    fi
    if [[ "${SKIP_RESTART}" != "1" ]]; then
        echo "   would restart ${WEB_SERVICE}.service"
    fi
    echo "== dry-run complete; nothing written =="
    exit 0
fi

echo "-- Backup --"
if [[ -n "${PRIOR_COMMIT:-}" ]]; then
    LIVE="${LIVE}" PRIOR_COMMIT="${PRIOR_COMMIT}" bash "${REPO_ROOT}/scripts/snapshot-prior-release.sh" "${BACKUP}"
else
    mkdir -p "${BACKUP}"
    for f in portal/landing.html portal/symonchat.html portal/administration.html portal/index.html \
             portal/css/symon.css portal/js/app.js portal/js/chat_app.js portal/js/admin_app.js \
             portal/server.py portal/run_portal.sh \
             engine/api/app.py \
             engine/api/hooks/auth_hook.py engine/api/hooks/billing_hook.py engine/api/hooks/chat_guard.py engine/api/hooks/connector_hook.py engine/api/hooks/cpp_hook.py engine/api/hooks/model_hook.py \
             scripts/start_stack.sh start_stack.sh .gitignore portal/flask_app.py portal/requirements-flask.txt; do
        dest="${BACKUP}/${f}"
        if [[ -f "${LIVE}/${f}" ]]; then
            mkdir -p "$(dirname "${dest}")"
            [[ -f "${dest}" ]] || cp -a "${LIVE}/${f}" "${dest}"
        fi
    done
    mkdir -p "${BACKUP}/portal/web"
    if [[ -d "${LIVE}/portal/web/src" ]]; then
        [[ -d "${BACKUP}/portal/web/src" ]] || cp -a "${LIVE}/portal/web/src" "${BACKUP}/portal/web/src"
    fi
    if [[ -d "${LIVE}/portal/web/dist" ]]; then
        [[ -d "${BACKUP}/portal/web/dist" ]] || cp -a "${LIVE}/portal/web/dist" "${BACKUP}/portal/web/dist"
        echo "   backed up previous portal/web/dist (React→React rollback-ready)"
    else
        # Mark absence so rollback knows the previous state had no React dist.
        : > "${BACKUP}/portal/web/.no_previous_dist"
        echo "   no previous portal/web/dist to back up (first React deploy)"
    fi
    echo "   backup complete in ${BACKUP}"
fi

# ---------- Copy files ----------
if [[ ${SAME_TREE} -eq 1 ]]; then
    echo "-- In-place checkout (WT == LIVE): files already in place; skipping self-copy --"
else
    echo "-- Copying files --"
    cp -a "${WT}/portal/flask_app.py"           "${LIVE}/portal/flask_app.py"
    cp -a "${WT}/portal/requirements-flask.txt" "${LIVE}/portal/requirements-flask.txt"

    mkdir -p "${LIVE}/portal/web"
    for sub in "${WEB_SUBDIRS[@]}"; do
        if [[ -e "${WT}/portal/web/${sub}" ]]; then
            rm -rf "${LIVE}/portal/web/${sub}"
            cp -a "${WT}/portal/web/${sub}" "${LIVE}/portal/web/${sub}"
        fi
    done

    # Defensive: create target dirs in case a partial LIVE layout is missing one.
    mkdir -p "${LIVE}/engine/api/hooks" "${LIVE}/portal/css" "${LIVE}/portal/js"
    cp -a "${WT}/engine/api/app.py"                "${LIVE}/engine/api/app.py"
    cp -a "${WT}/engine/api/hooks/auth_hook.py"    "${LIVE}/engine/api/hooks/auth_hook.py"
    cp -a "${WT}/engine/api/hooks/billing_hook.py" "${LIVE}/engine/api/hooks/billing_hook.py"
    [[ -f "${WT}/engine/api/hooks/chat_guard.py" ]] && cp -a "${WT}/engine/api/hooks/chat_guard.py" "${LIVE}/engine/api/hooks/chat_guard.py"
    [[ -f "${WT}/engine/api/hooks/connector_hook.py" ]] && cp -a "${WT}/engine/api/hooks/connector_hook.py" "${LIVE}/engine/api/hooks/connector_hook.py"
    cp -a "${WT}/engine/api/hooks/cpp_hook.py"     "${LIVE}/engine/api/hooks/cpp_hook.py"
    [[ -f "${WT}/engine/api/hooks/model_hook.py" ]] && cp -a "${WT}/engine/api/hooks/model_hook.py" "${LIVE}/engine/api/hooks/model_hook.py"

    cp -a "${WT}/portal/landing.html"        "${LIVE}/portal/landing.html"
    cp -a "${WT}/portal/symonchat.html"      "${LIVE}/portal/symonchat.html"
    cp -a "${WT}/portal/administration.html" "${LIVE}/portal/administration.html"
    cp -a "${WT}/portal/index.html"          "${LIVE}/portal/index.html"
    cp -a "${WT}/portal/css/symon.css"       "${LIVE}/portal/css/symon.css"
    cp -a "${WT}/portal/js/app.js"           "${LIVE}/portal/js/app.js"
    cp -a "${WT}/portal/js/chat_app.js"      "${LIVE}/portal/js/chat_app.js"
    cp -a "${WT}/portal/js/admin_app.js"     "${LIVE}/portal/js/admin_app.js"

    cp -a "${WT}/.gitignore" "${LIVE}/.gitignore"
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
# Prefers .venv/bin/python and falls back to stdlib portal/server.py if unavailable.
set -euo pipefail
PORTAL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${PORTAL_DIR}/.." && pwd)"
export PORTAL_PORT="$(tr -d '[:space:]' < "${PORTAL_DIR}/PORT")"
export PORTAL_HOST="${PORTAL_HOST:-127.0.0.1}"
export PORTAL_API_UPSTREAM="${PORTAL_API_UPSTREAM:-http://127.0.0.1:9100}"
export PORTAL_MCP_UPSTREAM="${PORTAL_MCP_UPSTREAM:-http://127.0.0.1:9300}"
if [[ -x "${PORTAL_DIR}/.venv/bin/python" ]]; then
    PY="${PORTAL_DIR}/.venv/bin/python"
elif [[ -x "${STACK_ROOT}/.venv/bin/python" ]]; then
    PY="${STACK_ROOT}/.venv/bin/python"
else
    PY="$(command -v python3)"
fi
if [[ "${PORTAL_LEGACY:-0}" != "1" ]] \
   && [[ -f "${PORTAL_DIR}/web/dist/index.html" ]] \
   && "${PY}" -c "import flask, waitress" >/dev/null 2>&1; then
    exec "${PY}" -u "${PORTAL_DIR}/flask_app.py"
fi
exec "${PY}" -u "${PORTAL_DIR}/server.py"
LAUNCHER
    chmod +x "${LIVE}/portal/run_portal.sh"
fi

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
    echo "-- SKIP_RESTART=1: files are STAGED on disk; service was NOT restarted --"
    echo "   NOTE: this is NOT a dry run. Backup is at ${BACKUP}; files are in place."
    echo "   Finalize with:   systemctl --user restart ${WEB_SERVICE}"
    echo "   Rollback with:   BACKUP=${BACKUP} bash ${REPO_ROOT}/scripts/rollback-react-flask.sh"
    exit 0
fi

# ---------- Pre-restart recheck (fail-closed) ----------
# Run the same preflight AGAIN immediately before the restart. If a trainer
# appeared between the initial check and now, if a baseline pid disappeared,
# if any current trainer now shares the web service cgroup, or if pgrep
# discovery itself fails, refuse without restarting. Files are already
# written at this point — rollback cleans them up.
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

GUEST_ROUTES=$(curl -sS --max-time 5 http://127.0.0.1:9100/openapi.json \
    | python3 -c 'import sys,json; d=json.load(sys.stdin); print(len([p for p in d.get("paths",{}) if "guest" in p]))')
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

if ! curl -sS --max-time 5 http://127.0.0.1:8000/ | head -c 500 | grep -q 'id="root"'; then
    echo "FATAL: / does not look like the React entry; roll back NOW."
    exit 23
fi
echo "   / serves React entry"

for nav_path in /architecture/ /gallery/ /pricing/ /symonchat/ /administration/; do
    nav_code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:8000${nav_path}")
    if [[ "${nav_code}" != "200" ]]; then
        echo "FATAL: ${nav_path} returned ${nav_code} (expected 200); roll back NOW."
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
echo "   canonical routes (200), /design-preview (301), and admin API gates (401) verified"

# Baseline-pid aliveness — a trainer that disappeared is a DEPLOY FAILURE.
if ! check_expected_trainers_alive "${TRAIN_PIDS_PRE[@]}"; then
    echo "FATAL: one or more baseline trainer pid(s) disappeared across the restart."
    echo "       deploy MUST NOT report success; running rollback is strongly advised."
    exit 24
fi

POST_STEP=$(tail -1 "${LIVE}/SymonTraining/learn_by_bin/fineweb_322m/runs/fineweb_322m.log" 2>/dev/null \
    | grep -oE 'step [0-9]+/[0-9]+' | head -1 || echo "unknown")
echo "   trainer was ${PRE_STEP}, now ${POST_STEP}"

echo "== deploy OK =="
echo "   backup  : ${BACKUP}"
echo "   rollback: bash ${REPO_ROOT}/scripts/rollback-react-flask.sh BACKUP=${BACKUP}"
