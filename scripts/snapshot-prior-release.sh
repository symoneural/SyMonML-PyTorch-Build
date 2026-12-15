#!/usr/bin/env bash
# scripts/snapshot-prior-release.sh
#
# Capture a TRUE active-prior-release rollback snapshot BEFORE rebuilding
# portal/web/dist/ in a single-checkout repo. Combines:
#   1. All tracked backend, template, launcher, and portal/web/src files from
#      PRIOR_COMMIT (via `git show` / `git archive`) — NOT the newer edited
#      files already on disk — so rollback restores the actual prior release.
#   2. The currently-served live portal/web/dist/ tree verbatim from disk.
#   3. A `.files-absent-in-prior` manifest listing new files introduced after
#      PRIOR_COMMIT so rollback-react-flask.sh removes them cleanly.
#
# Usage:
#   PRIOR_COMMIT=a555348 bash scripts/snapshot-prior-release.sh [OUT_DIR]
set -euo pipefail

SELF="${BASH_SOURCE[0]}"
REPO_ROOT="$(cd "$(dirname "${SELF}")/.." && pwd)"
LIVE="${LIVE:-${REPO_ROOT}}"
PRIOR_COMMIT="${PRIOR_COMMIT:-a555348bd11716771c47f314e23bf85db403e62b}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${1:-${BACKUP:-${LIVE}/.deploy-backup/prior-${PRIOR_COMMIT:0:7}-${STAMP}}}"

git -C "${LIVE}" cat-file -e "${PRIOR_COMMIT}^{commit}" 2>/dev/null || {
    echo "FATAL: PRIOR_COMMIT '${PRIOR_COMMIT}' is not a valid commit in ${LIVE}" >&2
    exit 2
}

if [[ -e "${OUT_DIR}" ]]; then
    echo "FATAL: snapshot destination already exists: ${OUT_DIR}" >&2
    exit 3
fi

mkdir -p "${OUT_DIR}/portal/web"
: > "${OUT_DIR}/.files-absent-in-prior"

TRACKED_FILES=(
    engine/api/app.py
    engine/api/dependencies.py
    engine/api/schemas.py
    engine/api/stdio_server.py
    engine/api/webhook_edge.py
    portal/flask_app.py
    portal/requirements-flask.txt
    portal/run_portal.sh
    portal/design/symon-design-tokens.json
    .gitignore
)
for tree in shared engine/app engine/api/routes engine/api/hooks engine/training/transformer_torch engine/learning; do
    while IFS= read -r rel; do
        [[ -n "${rel}" ]] || continue
        case " ${TRACKED_FILES[*]} " in
            *" ${rel} "*) ;;
            *) TRACKED_FILES+=("${rel}") ;;
        esac
    done < <(
        {
            git -C "${LIVE}" ls-tree -r --name-only "${PRIOR_COMMIT}" "${tree}" 2>/dev/null || true
            git -C "${LIVE}" ls-tree -r --name-only HEAD "${tree}" 2>/dev/null || true
        } | sort -u
    )
done

extracted=0
absent=0
for rel in "${TRACKED_FILES[@]}"; do
    if git -C "${LIVE}" cat-file -e "${PRIOR_COMMIT}:${rel}" 2>/dev/null; then
        dest="${OUT_DIR}/${rel}"
        mkdir -p "$(dirname "${dest}")"
        git -C "${LIVE}" show "${PRIOR_COMMIT}:${rel}" > "${dest}"
        if [[ "${rel}" == *.sh ]]; then
            chmod +x "${dest}"
        fi
        extracted=$((extracted + 1))
    else
        echo "${rel}" >> "${OUT_DIR}/.files-absent-in-prior"
        absent=$((absent + 1))
    fi
done

# Extract prior portal/web/src tree cleanly from PRIOR_COMMIT
if git -C "${LIVE}" ls-tree -d --name-only "${PRIOR_COMMIT}" portal/web/src | grep -q .; then
    git -C "${LIVE}" archive "${PRIOR_COMMIT}" portal/web/src | tar -x -C "${OUT_DIR}"
fi

# Copy currently-served live portal/web/dist verbatim from disk
if [[ -d "${LIVE}/portal/web/dist" ]]; then
    cp -a "${LIVE}/portal/web/dist" "${OUT_DIR}/portal/web/dist"
else
    : > "${OUT_DIR}/portal/web/.no_previous_dist"
fi

echo "== prior-release snapshot ready =="
echo "   prior commit : ${PRIOR_COMMIT}"
echo "   snapshot dir : ${OUT_DIR}"
echo "   extracted    : ${extracted} files from ${PRIOR_COMMIT:0:7}; ${absent} newer files marked for cleanup on rollback"
echo "   rollback cmd : BACKUP=${OUT_DIR} bash ${REPO_ROOT}/scripts/rollback-react-flask.sh"
