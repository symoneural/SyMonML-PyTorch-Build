#!/usr/bin/env bash
# scripts/rollback-react-flask.sh
#
# Restore every file backed up by deploy-react-flask.sh / snapshot-prior-release.sh
# using the unified manifest (shared/release_manifest.py), removing any newer files
# introduced by the candidate release and verifying restored SHA-256 hashes.
#
# Usage:
#   BACKUP=<path> bash scripts/rollback-react-flask.sh
#   bash scripts/rollback-react-flask.sh BACKUP=<path>
#   bash scripts/rollback-react-flask.sh BACKUP=<path> --dry-run
#
# Flags / Env:
#   --dry-run                  : print what would change; write NOTHING; do NOT restart
#   SKIP_RESTART=1             : restore files + verify hashes; do NOT restart systemd service
#   SYMON_FORBID_LIVE_ROOT=1   : hard guard refusing LIVE/BACKUP inside /home/google/SymonStack
#   SYMON_RELEASE_ALLOWED_ROOT : hard guard confining LIVE/BACKUP inside this directory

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
        BACKUP=*) BACKUP="${arg#BACKUP=}" ;;
        LIVE=*) LIVE="${arg#LIVE=}" ;;
        WEB_SERVICE=*) WEB_SERVICE="${arg#WEB_SERVICE=}" ;;
        TRAIN_PATTERN=*) TRAIN_PATTERN="${arg#TRAIN_PATTERN=}" ;;
        --dry-run) DRY_RUN=1 ;;
        --help|-h) sed -n '2,18p' "${SELF}"; exit 0 ;;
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
if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "   --dry-run: no files will be written, no service will be restarted"
fi
if [[ "${SKIP_RESTART}" == "1" && ${DRY_RUN} -eq 0 ]]; then
    echo "   SKIP_RESTART=1 : files WILL be written; service will not be restarted"
fi

# Preflight: capture AND validate the trainer baseline strictly before any file write.
if ! capture_and_validate_trainer_baseline "${TRAIN_PATTERN}" "${WEB_SERVICE}.service"; then
    echo "FATAL: trainer baseline could not be captured and validated (see above)."
    echo "       rollback exited before any file restore and before any service restart."
    exit 10
fi
TRAIN_PIDS_PRE=("${BASELINE_PIDS[@]}")

if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "-- Plan (dry-run) --"
    "${PYTHON_TOOL}" "${MANIFEST_TOOL}" rollback --live "${LIVE}" --backup "${BACKUP}" --dry-run
    [[ "${SKIP_RESTART}" != "1" ]] && echo "   would restart ${WEB_SERVICE}.service"
    echo "== dry-run complete; nothing written =="
    exit 0
fi

echo "-- Restoring from backup (unified manifest) --"
"${PYTHON_TOOL}" "${MANIFEST_TOOL}" rollback --live "${LIVE}" --backup "${BACKUP}"

if [[ "${SKIP_RESTART}" == "1" ]]; then
    echo "-- SKIP_RESTART=1: files restored and verified; service NOT restarted --"
    echo "   NOTE: this is NOT a dry run. Finalize with: systemctl --user restart ${WEB_SERVICE}"
    exit 0
fi

echo "-- Pre-restart recheck --"
if ! verify_trainers_unchanged_or_fail "${TRAIN_PATTERN}" "${WEB_SERVICE}.service" \
        "${TRAIN_PIDS_PRE[*]}"; then
    echo "FATAL: pre-restart trainer recheck refused; NOT restarting ${WEB_SERVICE}.service."
    echo "       rollback files are restored on disk but the service was not touched."
    echo "       detach any new trainer and re-run the rollback with SKIP_RESTART unset."
    exit 25
fi

echo "-- Restarting ${WEB_SERVICE}.service --"
systemctl --user restart "${WEB_SERVICE}"
sleep 3

if ! curl -sS --max-time 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/health | grep -q 200; then
    echo "FATAL: /health not 200 after rollback"
    exit 11
fi
echo "   /health 200 OK"

if ! check_expected_trainers_alive "${TRAIN_PIDS_PRE[@]}"; then
    echo "FATAL: a baseline trainer pid disappeared across the rollback restart."
    echo "       rollback MUST NOT report success; investigate ${WEB_SERVICE}.service."
    exit 26
fi

echo "== rollback OK =="
