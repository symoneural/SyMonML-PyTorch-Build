#!/usr/bin/env bash
# scripts/rollback-react-flask.sh
#
# Restore every file deploy-react-flask.sh backed up. Leaves the new files
# (portal/flask_app.py, portal/web/, portal/requirements-flask.txt) on disk —
# they just sit idle once run_portal.sh runs server.py again.
#
# Usage:
#   BACKUP=<path> bash scripts/rollback-react-flask.sh
#   bash scripts/rollback-react-flask.sh BACKUP=<path>
#
# Env overrides same as the deploy script.

set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
# shellcheck source=lib/preflight.sh
source "${REPO_ROOT}/scripts/lib/preflight.sh"

# Allow BACKUP=xxx as positional arg form too
for arg in "$@"; do
    case "${arg}" in
        BACKUP=*) BACKUP="${arg#BACKUP=}" ;;
        LIVE=*) LIVE="${arg#LIVE=}" ;;
        WEB_SERVICE=*) WEB_SERVICE="${arg#WEB_SERVICE=}" ;;
        TRAIN_PATTERN=*) TRAIN_PATTERN="${arg#TRAIN_PATTERN=}" ;;
        --help|-h) sed -n '2,15p' "${SELF}"; exit 0 ;;
    esac
done

LIVE="${LIVE:-/home/google/SymonStack}"
WEB_SERVICE="${WEB_SERVICE:-symonstack}"
TRAIN_PATTERN="${TRAIN_PATTERN:-train_bin.py}"
SKIP_RESTART="${SKIP_RESTART:-0}"

if [[ -z "${BACKUP:-}" ]]; then
    echo "FATAL: BACKUP is required. Example:" >&2
    echo "  BACKUP=${REPO_ROOT}/.deploy-backup/<timestamp> bash ${SELF}" >&2
    exit 2
fi

[[ -d "${BACKUP}" ]] || { echo "FATAL: backup dir ${BACKUP} missing"; exit 1; }

echo "== rollback-react-flask =="
echo "   backup  : ${BACKUP}"
echo "   target  : ${LIVE}"
echo "   service : ${WEB_SERVICE}"

# Preflight: same cgroup check — must not reap trainer on rollback either.
check_trainer_isolation "${TRAIN_PATTERN}" "${WEB_SERVICE}.service" || exit 12

# Restore every backed-up file (relative path under BACKUP).
restored=0
while IFS= read -r -d '' src; do
    rel="${src#${BACKUP}/}"
    dest="${LIVE}/${rel}"
    mkdir -p "$(dirname "${dest}")"
    cp -a "${src}" "${dest}"
    echo "   restored ${rel}"
    restored=$((restored + 1))
done < <(find "${BACKUP}" -type f -print0)
echo "   ${restored} files restored"

if [[ "${SKIP_RESTART}" == "1" ]]; then
    echo "-- SKIP_RESTART=1: files restored, service NOT restarted --"
    exit 0
fi

echo "-- Restarting ${WEB_SERVICE}.service --"
systemctl --user restart "${WEB_SERVICE}"
sleep 3

if ! curl -sS --max-time 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health | grep -q 200; then
    echo "FATAL: /health not 200 after rollback"
    exit 11
fi
echo "   /health 200 OK"

check_training_still_running "${TRAIN_PATTERN}" || true

echo "== rollback OK =="
