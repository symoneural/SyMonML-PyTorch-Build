#!/usr/bin/env bash
# ==============================================================================
# sync_artifacts.sh — Native S3 / MinIO Artifact Sync (Push / Pull / Verify)
# ==============================================================================
# Syncs all model checkpoints & binary dataset shards (*.pt, *.bin, *.safetensors,
# *.gguf) between this repository and an S3-compatible bucket (default: local MinIO).
# Zero secrets are stored in this repo — credentials live in ~/.mc/config.json.
#
# Usage:
#   bash sync_artifacts.sh push      # Upload all local artifacts to bucket
#   bash sync_artifacts.sh pull      # Download all bucket artifacts into repo
#   bash sync_artifacts.sh verify    # Verify every local artifact matches bucket bytes
#   bash sync_artifacts.sh list      # List all artifacts currently in bucket
#
# Optional overrides:
#   MINIO_ALIAS=local MINIO_BUCKET=symon-model-training bash sync_artifacts.sh push
#   FORCE=1 bash sync_artifacts.sh push   # Re-upload even if remote size matches
# ==============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MINIO_ALIAS="${MINIO_ALIAS:-local}"
MINIO_BUCKET="${MINIO_BUCKET:-symon-model-training}"
FORCE="${FORCE:-0}"
BUCKET_URI="${MINIO_ALIAS}/${MINIO_BUCKET}"

# Locate native MinIO Client (mc) without requiring PATH edits
find_mc() {
    if command -v mc >/dev/null 2>&1; then
        command -v mc
        return 0
    fi
    if [[ -x "${HOME}/go/bin/mc" ]]; then
        echo "${HOME}/go/bin/mc"
        return 0
    fi
    if command -v go >/dev/null 2>&1; then
        local gopath_mc
        gopath_mc="$(go env GOPATH)/bin/mc"
        if [[ -x "${gopath_mc}" ]]; then
            echo "${gopath_mc}"
            return 0
        fi
    fi
    echo "ERROR: MinIO client 'mc' not found. Install with: go install github.com/minio/mc@latest" >&2
    exit 1
}

MC_BIN="$(find_mc)"

# Ensure bucket is reachable
check_bucket() {
    if ! "${MC_BIN}" ls "${BUCKET_URI}" >/dev/null 2>&1; then
        echo "ERROR: Cannot reach bucket '${BUCKET_URI}'." >&2
        echo "Check MinIO status:  systemctl --user status minio.service" >&2
        echo "Check mc alias:      ${MC_BIN} alias list" >&2
        exit 1
    fi
}

# List all local artifact paths relative to REPO_ROOT
list_local_artifacts() {
    (
        cd "${REPO_ROOT}"
        find . \
            -path './.git' -prune -o \
            -path './.venv' -prune -o \
            -type f \( -name '*.pt' -o -name '*.bin' -o -name '*.safetensors' -o -name '*.gguf' \) \
            -print | sed 's|^\./||' | sort
    )
}

# Get remote object byte size (prints -1 if missing)
remote_size() {
    local rel="$1"
    local out
    if ! out="$("${MC_BIN}" stat --json "${BUCKET_URI}/${rel}" 2>/dev/null)"; then
        echo "-1"
        return 0
    fi
    python3 -c '
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    d = json.loads(line)
    if d.get("status") == "success" and "size" in d:
        print(int(d["size"]))
        sys.exit(0)
print(-1)
' <<< "${out}"
}

cmd_push() {
    check_bucket
    mapfile -t files < <(list_local_artifacts)
    if [[ ${#files[@]} -eq 0 ]]; then
        echo "No local artifact files (*.pt, *.bin, *.safetensors, *.gguf) found."
        exit 0
    fi

    echo "=== Pushing ${#files[@]} artifacts to ${BUCKET_URI} ==="
    # Direction-of-truth safety: if the remote already has the file with a
    # different size, that's a CONFLICT (two machines wrote). Previously push
    # would silently overwrite a newer remote with a local that happened to be
    # older — easy way to lose training progress another box just saved.
    # Policy: skip the conflicting file and ask for FORCE=1 to override.
    local uploaded=0 skipped=0 conflicted=0
    for rel in "${files[@]}"; do
        local local_path="${REPO_ROOT}/${rel}"
        local lsize rsize
        lsize="$(stat -c%s "${local_path}")"
        rsize="$(remote_size "${rel}")"

        if [[ "${FORCE}" != "1" && "${rsize}" == "${lsize}" ]]; then
            printf "[SKIP] %s (%s bytes already in bucket)\n" "${rel}" "${lsize}"
            skipped=$((skipped + 1))
        elif [[ "${FORCE}" != "1" && "${rsize}" != "-" && "${rsize}" != "${lsize}" ]]; then
            printf "[CONFLICT] %s (local=%s remote=%s bytes); refusing to overwrite — set FORCE=1 to push anyway\n" \
                "${rel}" "${lsize}" "${rsize}" >&2
            conflicted=$((conflicted + 1))
        else
            printf "[PUSH] %s (%s bytes)...\n" "${rel}" "${lsize}"
            "${MC_BIN}" cp "${local_path}" "${BUCKET_URI}/${rel}"
            uploaded=$((uploaded + 1))
        fi
    done
    echo "=== Push complete: ${uploaded} uploaded, ${skipped} already up-to-date, ${conflicted} conflicts ==="
    [[ ${conflicted} -gt 0 ]] && exit 7 || true
}

cmd_pull() {
    check_bucket
    echo "=== Pulling artifacts from ${BUCKET_URI} into ${REPO_ROOT} ==="
    local listing
    listing="$("${MC_BIN}" ls --recursive --json "${BUCKET_URI}" || true)"
    if [[ -z "${listing}" ]]; then
        echo "Bucket ${BUCKET_URI} is empty."
        exit 0
    fi

    local downloaded=0 skipped=0 conflicted=0
    # Direction-of-truth safety: if the local already has the file with a
    # different size, that's a CONFLICT (local wrote after last pull). Pull
    # previously overwrote the newer local with whatever the bucket had,
    # which on a training box clobbers in-flight checkpoints. Refuse unless
    # FORCE=1.
    while IFS=$'\t' read -r key rsize; do
        [[ -z "${key}" ]] && continue
        local local_path="${REPO_ROOT}/${key}"
        mkdir -p "$(dirname "${local_path}")"
        local lsize="-1"
        if [[ -f "${local_path}" ]]; then
            lsize="$(stat -c%s "${local_path}")"
        fi

        if [[ "${FORCE}" != "1" && "${lsize}" == "${rsize}" ]]; then
            printf "[SKIP] %s (%s bytes already local)\n" "${key}" "${lsize}"
            skipped=$((skipped + 1))
        elif [[ "${FORCE}" != "1" && "${lsize}" != "-1" && "${lsize}" != "${rsize}" ]]; then
            printf "[CONFLICT] %s (local=%s remote=%s bytes); refusing to overwrite — set FORCE=1 to pull anyway\n" \
                "${key}" "${lsize}" "${rsize}" >&2
            conflicted=$((conflicted + 1))
        else
            printf "[PULL] %s (%s bytes)...\n" "${key}" "${rsize}"
            "${MC_BIN}" cp "${BUCKET_URI}/${key}" "${local_path}"
            downloaded=$((downloaded + 1))
        fi
    done < <(python3 -c '
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    d = json.loads(line)
    if d.get("type") == "file" and "key" in d and "size" in d:
        print(str(d["key"]) + "\t" + str(int(d["size"])))
' <<< "${listing}")

    echo "=== Pull complete: ${downloaded} downloaded, ${skipped} already up-to-date, ${conflicted} conflicts ==="
    [[ ${conflicted} -gt 0 ]] && exit 7 || true
}

cmd_verify() {
    check_bucket
    mapfile -t files < <(list_local_artifacts)
    echo "=== Verifying ${#files[@]} local artifacts against ${BUCKET_URI} ==="
    local ok=0 fail=0 total_bytes=0

    for rel in "${files[@]}"; do
        local local_path="${REPO_ROOT}/${rel}"
        local lsize rsize
        lsize="$(stat -c%s "${local_path}")"
        rsize="$(remote_size "${rel}")"
        total_bytes=$((total_bytes + lsize))

        if [[ "${rsize}" == "${lsize}" ]]; then
            printf "[OK]      %-65s %12s bytes\n" "${rel}" "${lsize}"
            ok=$((ok + 1))
        elif [[ "${rsize}" == "-1" ]]; then
            printf "[MISSING] %-65s local=%s bytes\n" "${rel}" "${lsize}"
            fail=$((fail + 1))
        else
            printf "[MISMATCH] %-64s local=%s remote=%s\n" "${rel}" "${lsize}" "${rsize}"
            fail=$((fail + 1))
        fi
    done

    local total_gb
    total_gb="$(python3 -c 'import sys; print(f"{int(sys.argv[1]) / (1024**3):.2f}")' "${total_bytes}")"
    echo "--------------------------------------------------------------------------"
    echo "Verified: ${ok}/${#files[@]} matched (${total_gb} GiB total), ${fail} failed."
    if [[ ${fail} -ne 0 ]]; then
        exit 1
    fi
}

cmd_list() {
    check_bucket
    "${MC_BIN}" ls --recursive --summarize "${BUCKET_URI}"
}

case "${1:-}" in
    push)   cmd_push ;;
    pull)   cmd_pull ;;
    verify) cmd_verify ;;
    list)   cmd_list ;;
    *)
        echo "Usage: bash $0 {push|pull|verify|list}"
        exit 2
        ;;
esac
