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

REPO_ROOT="${REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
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

MC_BIN="${MC_BIN:-$(find_mc)}"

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
            -path './.venv*' -prune -o \
            -path './*/.venv*' -prune -o \
            -path './.pytest_cache' -prune -o \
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

# remote_metadata_sha256 <rel>
#   Reads only S3 X-Amz-Checksum-Sha256 metadata (fast, no streaming fallback).
remote_metadata_sha256() {
    local rel="$1"
    local meta
    meta="$("${MC_BIN}" stat --json "${BUCKET_URI}/${rel}" 2>/dev/null)" || { echo ""; return 0; }
    printf '%s' "${meta}" | python3 -c '
import base64, json, sys
try:
    doc = json.loads(sys.stdin.read())
except Exception:
    sys.exit(0)
if not isinstance(doc, dict):
    sys.exit(0)
md = doc.get("metadata") or {}
for k in ("X-Amz-Checksum-Sha256", "x-amz-checksum-sha256"):
    val = md.get(k)
    if isinstance(val, str) and val:
        try:
            print(base64.b64decode(val).hex())
            sys.exit(0)
        except Exception:
            pass
'
}

# remote_content_hash <rel>
#   Reports a lowercase hex SHA-256 of the remote object's bytes. Prefers the
#   server-side `X-Amz-Checksum-Sha256` metadata (if uploaded with
#   `mc cp --checksum SHA256`, decoded from base64 to hex), falls back to
#   streaming the object through `mc cat | sha256sum` which is slow but exact.
#   Prints the empty string on any failure. Callers MUST fail closed on empty
#   output — a sync is not allowed to proceed on unverifiable remote content.
remote_content_hash() {
    local rel="$1"
    local sha
    sha="$(remote_metadata_sha256 "${rel}")"
    if [[ -n "${sha}" ]]; then
        printf '%s\n' "${sha}"
        return 0
    fi
    # Fallback: stream the object. Expensive — use only when server-side
    # checksum metadata is missing (object was uploaded without
    # --checksum SHA256). Fails silently (returns empty) if `mc cat` errors.
    if sha="$("${MC_BIN}" cat "${BUCKET_URI}/${rel}" 2>/dev/null | sha256sum 2>/dev/null | awk '{print $1}')"; then
        if [[ -n "${sha}" && "${sha}" != "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" ]]; then
            printf '%s\n' "${sha}"
            return 0
        fi
    fi
    echo ""
}

# local_content_hash <path>
#   Lowercase hex SHA-256 of a local file. Empty on error.
local_content_hash() {
    local path="$1"
    sha256sum "${path}" 2>/dev/null | awk '{print $1}'
}

cmd_push() {
    check_bucket
    mapfile -t files < <(list_local_artifacts)
    if [[ ${#files[@]} -eq 0 ]]; then
        echo "No local artifact files (*.pt, *.bin, *.safetensors, *.gguf) found."
        exit 0
    fi

    echo "=== Pushing ${#files[@]} artifacts to ${BUCKET_URI} ==="
    # Content-hash safety: refuse to overwrite a remote object whose bytes
    # differ from the local file we'd push (same bytes → skip; different
    # bytes → CONFLICT regardless of size equality; unverifiable remote
    # metadata → fail-closed — the sync is not allowed to proceed on a
    # remote we can't checksum). FORCE=1 overrides the CONFLICT path only;
    # it never overrides a verification failure.
    #
    # Every upload uses `mc cp --checksum SHA256` so the next verify has a
    # server-side checksum to read instead of streaming the object.
    local uploaded=0 skipped=0 conflicted=0 unverifiable=0
    for rel in "${files[@]}"; do
        local local_path="${REPO_ROOT}/${rel}"
        local lsize rsize lhash rhash
        lsize="$(stat -c%s "${local_path}")"
        rsize="$(remote_size "${rel}")"
        lhash="$(local_content_hash "${local_path}")"

        if [[ "${rsize}" == "-1" ]]; then
            printf "[PUSH] %s (%s bytes, first upload)...\n" "${rel}" "${lsize}"
            "${MC_BIN}" cp --checksum SHA256 "${local_path}" "${BUCKET_URI}/${rel}"
            uploaded=$((uploaded + 1))
            continue
        fi

        rhash="$(remote_content_hash "${rel}")"
        if [[ -z "${rhash}" ]]; then
            printf "[UNVERIFIABLE] %s: cannot read remote checksum (no X-Amz-Checksum-Sha256 and mc cat failed); refusing to proceed\n" \
                "${rel}" >&2
            unverifiable=$((unverifiable + 1))
            continue
        fi

        if [[ "${FORCE}" != "1" && "${lhash}" == "${rhash}" ]]; then
            printf "[SKIP] %s (content hash matches, %s bytes)\n" "${rel}" "${lsize}"
            skipped=$((skipped + 1))
        elif [[ "${FORCE}" != "1" ]]; then
            # Bytes differ (whether size matches or not). Treat same-size
            # different-content as a hard conflict — the size-only check in
            # the previous revision would have SKIPPED this silently.
            printf "[CONFLICT] %s (local sha256=%s… remote sha256=%s…); refusing to overwrite — FORCE=1 to push anyway\n" \
                "${rel}" "${lhash:0:12}" "${rhash:0:12}" >&2
            conflicted=$((conflicted + 1))
        else
            printf "[PUSH --force] %s (%s bytes)...\n" "${rel}" "${lsize}"
            "${MC_BIN}" cp --checksum SHA256 "${local_path}" "${BUCKET_URI}/${rel}"
            uploaded=$((uploaded + 1))
        fi
    done
    echo "=== Push complete: ${uploaded} uploaded, ${skipped} already up-to-date, ${conflicted} conflicts, ${unverifiable} unverifiable ==="
    if [[ ${conflicted} -gt 0 || ${unverifiable} -gt 0 ]]; then
        exit 7
    fi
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

    local downloaded=0 skipped=0 conflicted=0 unverifiable=0
    # Content-hash safety mirroring the push path: skip only when the local
    # file's SHA-256 matches the remote's SHA-256; CONFLICT on different
    # content regardless of size; fail-closed if the remote checksum is
    # unavailable (no X-Amz-Checksum-Sha256 AND mc cat fails). FORCE=1
    # overrides CONFLICT only; it never overrides an unverifiable remote.
    while IFS=$'\t' read -r key rsize; do
        [[ -z "${key}" ]] && continue
        local local_path="${REPO_ROOT}/${key}"
        mkdir -p "$(dirname "${local_path}")"
        local lsize="-1"
        if [[ -f "${local_path}" ]]; then
            lsize="$(stat -c%s "${local_path}")"
        fi

        if [[ "${lsize}" == "-1" ]]; then
            printf "[PULL] %s (%s bytes, first local)...\n" "${key}" "${rsize}"
            "${MC_BIN}" cp "${BUCKET_URI}/${key}" "${local_path}"
            downloaded=$((downloaded + 1))
            continue
        fi

        local lhash rhash
        lhash="$(local_content_hash "${local_path}")"
        rhash="$(remote_content_hash "${key}")"
        if [[ -z "${rhash}" ]]; then
            printf "[UNVERIFIABLE] %s: cannot read remote checksum; refusing to pull over an existing local\n" \
                "${key}" >&2
            unverifiable=$((unverifiable + 1))
            continue
        fi

        if [[ "${FORCE}" != "1" && "${lhash}" == "${rhash}" ]]; then
            printf "[SKIP] %s (content hash matches, %s bytes)\n" "${key}" "${lsize}"
            skipped=$((skipped + 1))
        elif [[ "${FORCE}" != "1" ]]; then
            printf "[CONFLICT] %s (local sha256=%s… remote sha256=%s…); refusing to overwrite — FORCE=1 to pull anyway\n" \
                "${key}" "${lhash:0:12}" "${rhash:0:12}" >&2
            conflicted=$((conflicted + 1))
        else
            printf "[PULL --force] %s (%s bytes)...\n" "${key}" "${rsize}"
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

    echo "=== Pull complete: ${downloaded} downloaded, ${skipped} already up-to-date, ${conflicted} conflicts, ${unverifiable} unverifiable ==="
    if [[ ${conflicted} -gt 0 || ${unverifiable} -gt 0 ]]; then
        exit 7
    fi
}

cmd_verify() {
    check_bucket
    mapfile -t files < <(list_local_artifacts)
    echo "=== Verifying ${#files[@]} local artifacts against ${BUCKET_URI} ==="
    local ok=0 fail=0 total_bytes=0
    local verify_sha="${VERIFY_SHA256:-0}"

    for rel in "${files[@]}"; do
        local local_path="${REPO_ROOT}/${rel}"
        local lsize rsize rmeta_sha lhash
        lsize="$(stat -c%s "${local_path}")"
        rsize="$(remote_size "${rel}")"
        total_bytes=$((total_bytes + lsize))

        if [[ "${rsize}" == "-1" ]]; then
            printf "[MISSING] %-65s local=%s bytes\n" "${rel}" "${lsize}"
            fail=$((fail + 1))
        elif [[ "${rsize}" != "${lsize}" ]]; then
            printf "[MISMATCH] %-64s local=%s remote=%s\n" "${rel}" "${lsize}" "${rsize}"
            fail=$((fail + 1))
        else
            rmeta_sha="$(remote_metadata_sha256 "${rel}")"
            if [[ -n "${rmeta_sha}" ]]; then
                lhash="$(local_content_hash "${local_path}")"
                if [[ "${lhash}" == "${rmeta_sha}" ]]; then
                    printf "[OK:SHA]  %-65s %12s bytes\n" "${rel}" "${lsize}"
                    ok=$((ok + 1))
                else
                    printf "[CORRUPT] %-65s local=%s remote=%s\n" "${rel}" "${lhash:0:12}" "${rmeta_sha:0:12}"
                    fail=$((fail + 1))
                fi
            elif [[ "${verify_sha}" == "1" ]]; then
                lhash="$(local_content_hash "${local_path}")"
                rmeta_sha="$(remote_content_hash "${rel}")"
                if [[ -n "${rmeta_sha}" && "${lhash}" == "${rmeta_sha}" ]]; then
                    printf "[OK:SHA]  %-65s %12s bytes\n" "${rel}" "${lsize}"
                    ok=$((ok + 1))
                else
                    printf "[CORRUPT] %-65s local=%s remote=%s\n" "${rel}" "${lhash:0:12}" "${rmeta_sha:0:12}"
                    fail=$((fail + 1))
                fi
            else
                printf "[OK]      %-65s %12s bytes\n" "${rel}" "${lsize}"
                ok=$((ok + 1))
            fi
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

cmd_cloud() {
    local dry_run="${1:-0}"
    local remote="${CLOUD_REMOTE:-symoncloud:SymonStack-MinIO-Backups}"
    if ! command -v rclone >/dev/null 2>&1; then
        echo "ERROR: rclone is not installed. Install rclone to mirror off-disk backups." >&2
        exit 1
    fi
    local args=(
        copy "${REPO_ROOT}" "${remote}"
        --filter "- .git/**"
        --filter "- .venv/**"
        --filter "- **/.venv/**"
    )
    if [[ "${CLOUD_INCLUDE_RUNS:-0}" != "1" ]]; then
        args+=(--filter "- **/runs/**")
    fi
    args+=(
        --filter "+ *.pt"
        --filter "+ *.bin"
        --filter "+ *.safetensors"
        --filter "+ *.gguf"
        --filter "- *"
        --stats-one-line
    )
    if [[ "${dry_run}" == "1" ]]; then
        args+=(--dry-run)
        echo "=== Off-disk cloud mirror DRY RUN -> ${remote} ==="
    else
        echo "=== Off-disk cloud mirror -> ${remote} ==="
    fi
    rclone "${args[@]}"
}

case "${1:-}" in
    push)          cmd_push ;;
    pull)          cmd_pull ;;
    verify)        cmd_verify ;;
    list)          cmd_list ;;
    cloud)         cmd_cloud 0 ;;
    cloud-dry-run) cmd_cloud 1 ;;
    *)
        echo "Usage: bash $0 {push|pull|verify|list|cloud|cloud-dry-run}"
        exit 2
        ;;
esac
