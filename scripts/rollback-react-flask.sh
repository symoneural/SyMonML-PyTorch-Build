#!/usr/bin/env bash
# scripts/rollback-react-flask.sh
#
# Restore every file deploy-react-flask.sh backed up, INCLUDING the previous
# portal/web/dist tree (so a React→React rollback restores the exact previous
# bundle hash, not just the vanilla HTML fallback).
#
# Usage:
#   BACKUP=<path> bash scripts/rollback-react-flask.sh
#   bash scripts/rollback-react-flask.sh BACKUP=<path>
#   bash scripts/rollback-react-flask.sh BACKUP=<path> --dry-run
#
# Flags:
#   --dry-run   : print what would change; write NOTHING; do NOT restart
#
# IMPORTANT distinction (same as deploy):
#   --dry-run       : touches no filesystem state at all
#   SKIP_RESTART=1  : fully writes the restored files; only the systemctl
#                     restart is skipped. Use this to stage a rollback a
#                     human will finalize with a manual restart. NOT a dry run.
#
# Preflight runs before any write: all-PID cgroup check (same code deploy
# uses). Rollback refuses too if the restart would reap a trainer.

set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
# shellcheck source=lib/preflight.sh
source "${REPO_ROOT}/scripts/lib/preflight.sh"

DRY_RUN=0
for arg in "$@"; do
    case "${arg}" in
        BACKUP=*) BACKUP="${arg#BACKUP=}" ;;
        LIVE=*) LIVE="${arg#LIVE=}" ;;
        WEB_SERVICE=*) WEB_SERVICE="${arg#WEB_SERVICE=}" ;;
        TRAIN_PATTERN=*) TRAIN_PATTERN="${arg#TRAIN_PATTERN=}" ;;
        --dry-run) DRY_RUN=1 ;;
        --help|-h) sed -n '2,24p' "${SELF}"; exit 0 ;;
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

# Preflight: capture AND validate the trainer baseline in one step. An
# empty baseline is accepted only when discovery EXPLICITLY returned no
# matches. A pgrep error exits BEFORE any file restore or service restart.
if ! capture_and_validate_trainer_baseline "${TRAIN_PATTERN}" "${WEB_SERVICE}.service"; then
    echo "FATAL: trainer baseline could not be captured and validated (see above)."
    echo "       rollback exited before any file restore and before any service restart."
    exit 10
fi
TRAIN_PIDS_PRE=("${BASELINE_PIDS[@]}")

# Enumerate what the restore will do.
# 1) Every regular file in BACKUP that is NOT under portal/web/dist/ is
#    restored to the same relative path under LIVE (replaces whatever's
#    there, or creates if absent).
# 2) If BACKUP has portal/web/dist, the LIVE portal/web/dist tree is
#    REPLACED wholesale (not merged) so stale newer files don't linger.
# 3) If BACKUP has portal/web/.no_previous_dist, the LIVE portal/web/dist
#    is REMOVED (rollback target was pre-React).

files_to_restore=()
while IFS= read -r -d '' src; do
    files_to_restore+=("${src#${BACKUP}/}")
done < <(find "${BACKUP}" -type f -not -path "${BACKUP}/portal/web/dist/*" -not -path "${BACKUP}/portal/web/src/*" -not -name '.no_previous_dist' -not -name '.files-absent-in-prior' -print0)

has_dist_backup=0
[[ -d "${BACKUP}/portal/web/dist" ]] && has_dist_backup=1
has_src_backup=0
[[ -d "${BACKUP}/portal/web/src" ]] && has_src_backup=1
has_no_prev_dist_marker=0
[[ -f "${BACKUP}/portal/web/.no_previous_dist" ]] && has_no_prev_dist_marker=1

echo "-- Plan --"
echo "   ${#files_to_restore[@]} regular files will be restored (each replaces live copy)"
if [[ -f "${BACKUP}/.files-absent-in-prior" ]]; then
    absent_count=$(grep -cv '^[[:space:]]*$' "${BACKUP}/.files-absent-in-prior" 2>/dev/null || echo 0)
    echo "   ${absent_count} newer file(s) absent in prior release WILL BE REMOVED"
fi

if [[ ${has_src_backup} -eq 1 ]]; then
    echo "   portal/web/src: WILL BE REPLACED from backup"
fi

if [[ ${has_dist_backup} -eq 1 ]]; then
    echo "   portal/web/dist: WILL BE REPLACED from backup (React→React rollback)"
elif [[ ${has_no_prev_dist_marker} -eq 1 ]]; then
    echo "   portal/web/dist: WILL BE REMOVED (previous state had no React bundle)"
else
    echo "   portal/web/dist: untouched (no backup marker; previous rollback target unclear)"
fi

if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "   (dry-run) files that would be restored:"
    for rel in "${files_to_restore[@]}"; do
        echo "     - ${rel}"
    done
    if [[ -f "${BACKUP}/.files-absent-in-prior" ]]; then
        echo "   (dry-run) newer files that would be removed:"
        while IFS= read -r abs_rel; do
            [[ -z "${abs_rel}" ]] && continue
            echo "     - ${abs_rel}"
        done < "${BACKUP}/.files-absent-in-prior"
    fi
    [[ "${SKIP_RESTART}" != "1" ]] && echo "   would restart ${WEB_SERVICE}.service"
    echo "== dry-run complete; nothing written =="
    exit 0
fi

# ---------- Restore ----------
restored=0
for rel in "${files_to_restore[@]}"; do
    src="${BACKUP}/${rel}"
    dest="${LIVE}/${rel}"
    mkdir -p "$(dirname "${dest}")"
    cp -a "${src}" "${dest}"
    echo "   restored ${rel}"
    restored=$((restored + 1))
done

if [[ -f "${BACKUP}/.files-absent-in-prior" ]]; then
    while IFS= read -r abs_rel; do
        [[ -z "${abs_rel}" ]] && continue
        if [[ -f "${LIVE}/${abs_rel}" ]]; then
            rm -f "${LIVE}/${abs_rel}"
            echo "   removed newer file absent in prior release: ${abs_rel}"
        fi
    done < "${BACKUP}/.files-absent-in-prior"
fi

if [[ ${has_src_backup} -eq 1 ]]; then
    rm -rf "${LIVE}/portal/web/src"
    cp -a "${BACKUP}/portal/web/src" "${LIVE}/portal/web/src"
    echo "   restored portal/web/src (previous React source tree)"
fi

if [[ ${has_dist_backup} -eq 1 ]]; then
    rm -rf "${LIVE}/portal/web/dist"
    cp -a "${BACKUP}/portal/web/dist" "${LIVE}/portal/web/dist"
    echo "   restored portal/web/dist (previous React bundle)"
elif [[ ${has_no_prev_dist_marker} -eq 1 ]]; then
    rm -rf "${LIVE}/portal/web/dist"
    echo "   removed portal/web/dist (previous state had no React bundle)"
fi

echo "   ${restored} files restored"

if [[ "${SKIP_RESTART}" == "1" ]]; then
    echo "-- SKIP_RESTART=1: files restored but service NOT restarted --"
    echo "   NOTE: this is NOT a dry run. Finalize with: systemctl --user restart ${WEB_SERVICE}"
    exit 0
fi

# Pre-restart recheck — same fail-closed check the deploy runs, applied right
# before the rollback's own restart.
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

# Post-restart: every baseline trainer must still be alive. Rollback failing
# to preserve the trainer is just as bad as deploy failing to.
if ! check_expected_trainers_alive "${TRAIN_PIDS_PRE[@]}"; then
    echo "FATAL: a baseline trainer pid disappeared across the rollback restart."
    echo "       rollback MUST NOT report success; investigate ${WEB_SERVICE}.service."
    exit 26
fi

echo "== rollback OK =="
