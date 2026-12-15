#!/usr/bin/env bash
# scripts/snapshot-prior-release.sh
#
# Capture a TRUE active-prior-release rollback snapshot BEFORE rebuilding
# portal/web/dist/ in a single-checkout repo, using the unified manifest
# (shared/release_manifest.py):
#   1. All managed backend, engine/app, shared, launcher, and portal/web files
#      from PRIOR_COMMIT via git show (exact same manifest rules as deploy).
#   2. The currently-served live portal/web/dist/ tree verbatim from disk.
#   3. release-manifest.json + .files-absent-in-prior listing files added after
#      PRIOR_COMMIT so rollback-react-flask.sh removes them and verifies SHA-256.
#
# Usage:
#   PRIOR_COMMIT=<sha> bash scripts/snapshot-prior-release.sh [OUT_DIR]
set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
MANIFEST_TOOL="${REPO_ROOT}/scripts/release_manifest_tool.py"
PYTHON_TOOL="${SYMON_RELEASE_PYTHON:-$(command -v python3)}"

LIVE="${LIVE:-${REPO_ROOT}}"
PRIOR_COMMIT="${PRIOR_COMMIT:-}"
if [[ -z "${PRIOR_COMMIT}" ]]; then
    echo "FATAL: PRIOR_COMMIT is required (refusing to guess an obsolete baseline commit)." >&2
    exit 2
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${1:-${BACKUP:-${LIVE}/.deploy-backup/prior-${PRIOR_COMMIT:0:7}-${STAMP}}}"

"${PYTHON_TOOL}" "${MANIFEST_TOOL}" snapshot-commit \
    --live "${LIVE}" \
    --prior-commit "${PRIOR_COMMIT}" \
    --backup "${OUT_DIR}"

echo "== prior-release snapshot ready =="
echo "   prior commit : ${PRIOR_COMMIT}"
echo "   snapshot dir : ${OUT_DIR}"
echo "   rollback cmd : BACKUP=${OUT_DIR} bash ${REPO_ROOT}/scripts/rollback-react-flask.sh"
