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
DECLARED_REGISTRY_EXPLICIT="${DECLARED_REGISTRY+1}"
DECLARED_REGISTRY="${DECLARED_REGISTRY:-${REPO_ROOT}/registry.json}"
DECLARED_ARTIFACTS_FILE="${DECLARED_ARTIFACTS_FILE:-}"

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

# Shared push worker used by both scanned local artifacts and declared artifacts.
# Mutates caller counters: uploaded, skipped, conflicted, unverifiable.
push_one_artifact() {
    local rel="$1"
    local local_path="$2"
    local tag="${3:-}"
    local lsize rsize lhash rhash
    lsize="$(stat -c%s "${local_path}")"
    rsize="$(remote_size "${rel}")"
    lhash="$(local_content_hash "${local_path}")"

    if [[ "${rsize}" == "-1" ]]; then
        printf "[PUSH%s] %s (%s bytes, first upload)...\n" "${tag}" "${rel}" "${lsize}"
        "${MC_BIN}" cp --checksum SHA256 "${local_path}" "${BUCKET_URI}/${rel}"
        uploaded=$((uploaded + 1))
        return 0
    fi

    rhash="$(remote_content_hash "${rel}")"
    if [[ -z "${rhash}" ]]; then
        printf "[UNVERIFIABLE%s] %s: cannot read remote checksum (no X-Amz-Checksum-Sha256 and mc cat failed); refusing to proceed\n" \
            "${tag}" "${rel}" >&2
        unverifiable=$((unverifiable + 1))
        return 0
    fi

    if [[ "${FORCE}" != "1" && "${lhash}" == "${rhash}" ]]; then
        printf "[SKIP%s] %s (content hash matches, %s bytes)\n" "${tag}" "${rel}" "${lsize}"
        skipped=$((skipped + 1))
    elif [[ "${FORCE}" != "1" ]]; then
        # Bytes differ (whether size matches or not). Treat same-size
        # different-content as a hard conflict — the size-only check in
        # the previous revision would have SKIPPED this silently.
        printf "[CONFLICT%s] %s (local sha256=%s… remote sha256=%s…); refusing to overwrite — FORCE=1 to push anyway\n" \
            "${tag}" "${rel}" "${lhash:0:12}" "${rhash:0:12}" >&2
        conflicted=$((conflicted + 1))
    else
        printf "[PUSH%s --force] %s (%s bytes)...\n" "${tag}" "${rel}" "${lsize}"
        "${MC_BIN}" cp --checksum SHA256 "${local_path}" "${BUCKET_URI}/${rel}"
        uploaded=$((uploaded + 1))
    fi
}

cmd_push() {
    check_bucket
    mapfile -t files < <(list_local_artifacts)

    local decl_output="" decl_err=0
    if decl_output="$(list_declared_artifacts)"; then
        :
    else
        decl_err=1
    fi

    local -a decl_lines=()
    if [[ -n "${decl_output}" ]]; then
        mapfile -t decl_lines <<< "${decl_output}"
    fi

    if [[ ${#files[@]} -eq 0 && ${#decl_lines[@]} -eq 0 && ${decl_err} -eq 0 ]]; then
        echo "No local or declared artifact files found."
        exit 0
    fi

    echo "=== Pushing ${#files[@]} local artifacts and ${#decl_lines[@]} declared artifacts to ${BUCKET_URI} ==="
    # Content-hash safety: refuse to overwrite a remote object whose bytes
    # differ from the local file we'd push (same bytes → skip; different
    # bytes → CONFLICT regardless of size equality; unverifiable remote
    # metadata → fail-closed — the sync is not allowed to proceed on a
    # remote we can't checksum). FORCE=1 overrides the CONFLICT path only;
    # it never overrides a verification failure.
    #
    # Every upload uses `mc cp --checksum SHA256` so the next verify has a
    # server-side checksum to read instead of streaming the object.
    local uploaded=0 skipped=0 conflicted=0 unverifiable=0 decl_missing=0 decl_mismatch=0
    local -A seen_keys=()

    for rel in "${files[@]}"; do
        seen_keys["${rel}"]=1
        push_one_artifact "${rel}" "${REPO_ROOT}/${rel}" ""
    done

    for line in "${decl_lines[@]}"; do
        [[ -z "${line}" ]] && continue
        local d_id d_key d_path d_exp d_in_root
        IFS=$'\t' read -r d_id d_key d_path d_exp d_in_root <<< "${line}"
        [[ -z "${d_key}" ]] && continue
        if [[ -n "${seen_keys["${d_key}"]:-}" ]]; then
            continue
        fi
        seen_keys["${d_key}"]=1
        if [[ ! -f "${d_path}" ]]; then
            printf "[MISSING:LOCAL] %s: declared artifact missing locally (model=%s path=%s)\n" \
                "${d_key}" "${d_id}" "${d_path}" >&2
            decl_missing=$((decl_missing + 1))
            continue
        fi
        local dlsize
        dlsize="$(stat -c%s "${d_path}")"
        if [[ "${d_exp}" != "-1" && "${dlsize}" != "${d_exp}" ]]; then
            printf "[MISMATCH:LOCAL] %s: local=%s expected=%s (model=%s path=%s)\n" \
                "${d_key}" "${dlsize}" "${d_exp}" "${d_id}" "${d_path}" >&2
            decl_mismatch=$((decl_mismatch + 1))
            continue
        fi
        push_one_artifact "${d_key}" "${d_path}" ":DECLARED"
    done

    echo "=== Push complete: ${uploaded} uploaded, ${skipped} already up-to-date, ${conflicted} conflicts, ${unverifiable} unverifiable, ${decl_missing} missing local declared, ${decl_mismatch} size mismatches, ${decl_err} declaration error(s) ==="
    if [[ ${conflicted} -gt 0 || ${unverifiable} -gt 0 ]]; then
        exit 7
    fi
    if [[ ${decl_missing} -gt 0 || ${decl_mismatch} -gt 0 || ${decl_err} -ne 0 ]]; then
        exit 1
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

# Resolve declared production / required artifacts from registry.json (and optional
# DECLARED_ARTIFACTS_FILE). Emits tab-separated lines:
#   <model_id>\t<bucket_key>\t<local_path>\t<expected_size_or_-1>\t<in_scan_root:yes|no>
# Exits non-zero with a loud [DECLARED:ERROR] line on stderr if a registry/manifest
# is malformed or an active_local/active/production model lacks a verifiable artifact.
list_declared_artifacts() {
    python3 - "${REPO_ROOT}" "${DECLARED_REGISTRY}" "${DECLARED_REGISTRY_EXPLICIT:-0}" "${DECLARED_ARTIFACTS_FILE}" <<'PY'
import json
import os
import sys
from pathlib import Path

repo_root = Path(sys.argv[1]).resolve()
stack_root = repo_root.parent
reg_raw = sys.argv[2]
reg_explicit = sys.argv[3] == "1"
extra_raw = sys.argv[4]

ACTIVE_STATUSES = {"active_local", "active", "production"}
errors = []
entries = []


def resolve_ref(raw_path: str) -> Path:
    p = Path(raw_path).expanduser()
    if p.is_absolute():
        return p
    cand_repo = repo_root / p
    if cand_repo.exists():
        return cand_repo
    cand_stack = stack_root / p
    if cand_stack.exists():
        return cand_stack
    return cand_stack


def is_in_scan_root(p: Path) -> bool:
    try:
        p.resolve().relative_to(repo_root)
        return True
    except Exception:
        return False


def derive_bucket_key(model_id: str, local_path: Path, explicit_key: str | None) -> str:
    if explicit_key:
        return explicit_key.lstrip("/")
    try:
        return local_path.resolve().relative_to(repo_root).as_posix()
    except Exception:
        return f"{model_id}/exports/{local_path.name}"


def add_item(model_id: str, item: dict) -> None:
    raw_local = item.get("local_path") or item.get("gguf_path") or item.get("path")
    if not isinstance(raw_local, str) or not raw_local.strip():
        errors.append(f"[DECLARED:ERROR] model={model_id}: declared artifact missing local_path")
        return
    local_path = resolve_ref(raw_local.strip())
    explicit_key = item.get("bucket_key")
    if explicit_key is not None and not isinstance(explicit_key, str):
        errors.append(f"[DECLARED:ERROR] model={model_id}: invalid bucket_key for {raw_local}")
        return
    bucket_key = derive_bucket_key(model_id, local_path, explicit_key.strip() if explicit_key else None)
    exp_raw = item.get("expected_size_bytes")
    if exp_raw is None:
        exp_raw = item.get("gguf_size_bytes")
    try:
        exp_size = int(exp_raw) if exp_raw is not None else -1
    except Exception:
        errors.append(f"[DECLARED:ERROR] model={model_id}: invalid expected_size_bytes={exp_raw!r}")
        return
    in_root = "yes" if is_in_scan_root(local_path) else "no"
    entries.append((model_id, bucket_key, str(local_path), exp_size, in_root))


def process_registry(reg_path: Path) -> None:
    try:
        doc = json.loads(reg_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"[DECLARED:ERROR] failed to parse registry {reg_path}: {exc}")
        return
    if not isinstance(doc, dict):
        errors.append(f"[DECLARED:ERROR] registry {reg_path} must be a JSON object")
        return

    top_declared = doc.get("declared_artifacts")
    if isinstance(top_declared, list):
        for item in top_declared:
            if isinstance(item, dict):
                add_item(str(item.get("id") or item.get("model_id") or "declared"), item)
            else:
                errors.append(f"[DECLARED:ERROR] non-object entry in declared_artifacts of {reg_path}")

    models = doc.get("models")
    if models is None:
        return
    if not isinstance(models, list):
        errors.append(f"[DECLARED:ERROR] registry {reg_path} 'models' must be a list")
        return

    for m in models:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or m.get("name") or "unknown")
        status = str(m.get("status") or "").strip().lower()
        req = m.get("required_artifacts")
        found_for_model = 0

        if isinstance(req, list):
            for item in req:
                if isinstance(item, dict):
                    add_item(mid, item)
                    found_for_model += 1
                else:
                    errors.append(f"[DECLARED:ERROR] model={mid}: non-object required_artifacts entry")

        if status in ACTIVE_STATUSES:
            local_paths = m.get("local_paths") or {}
            if not isinstance(local_paths, dict):
                errors.append(f"[DECLARED:ERROR] model={mid}: active model has invalid local_paths")
                continue
            comm_raw = local_paths.get("commissioning_report")
            if isinstance(comm_raw, str) and comm_raw.strip():
                comm_path = resolve_ref(comm_raw.strip())
                if not comm_path.is_file():
                    errors.append(
                        f"[DECLARED:ERROR] model={mid}: commissioning_report missing: {comm_path}"
                    )
                else:
                    try:
                        comm = json.loads(comm_path.read_text(encoding="utf-8"))
                    except Exception as exc:
                        errors.append(
                            f"[DECLARED:ERROR] model={mid}: failed to parse {comm_path}: {exc}"
                        )
                    else:
                        gguf_path = comm.get("gguf_path") if isinstance(comm, dict) else None
                        if isinstance(gguf_path, str) and gguf_path.strip():
                            add_item(
                                mid,
                                {
                                    "local_path": gguf_path,
                                    "bucket_key": comm.get("bucket_key"),
                                    "expected_size_bytes": comm.get("gguf_size_bytes"),
                                },
                            )
                            found_for_model += 1
                        else:
                            errors.append(
                                f"[DECLARED:ERROR] model={mid}: {comm_path} missing gguf_path"
                            )
            if found_for_model == 0:
                errors.append(
                    f"[DECLARED:ERROR] model={mid} (status={status}): active model declares no verifiable artifact"
                )


if reg_raw:
    reg_p = Path(reg_raw)
    if reg_p.is_file():
        process_registry(reg_p)
    elif reg_explicit:
        errors.append(f"[DECLARED:ERROR] DECLARED_REGISTRY not found: {reg_p}")

if extra_raw:
    extra_p = Path(extra_raw)
    if not extra_p.is_file():
        errors.append(f"[DECLARED:ERROR] DECLARED_ARTIFACTS_FILE not found: {extra_p}")
    else:
        try:
            extra_doc = json.loads(extra_p.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"[DECLARED:ERROR] failed to parse {extra_p}: {exc}")
        else:
            items = extra_doc.get("declared_artifacts") if isinstance(extra_doc, dict) else extra_doc
            if not isinstance(items, list):
                errors.append(f"[DECLARED:ERROR] {extra_p} must contain a JSON list or 'declared_artifacts' list")
            else:
                for item in items:
                    if isinstance(item, dict):
                        add_item(str(item.get("id") or item.get("model_id") or "declared"), item)
                    else:
                        errors.append(f"[DECLARED:ERROR] non-object entry in {extra_p}")

for err in errors:
    sys.stderr.write(err + "\n")

seen = set()
for mid, bkey, lpath, exp_size, in_root in entries:
    sig = (bkey, lpath)
    if sig in seen:
        continue
    seen.add(sig)
    print(f"{mid}\t{bkey}\t{lpath}\t{exp_size}\t{in_root}")

if errors:
    sys.exit(1)
PY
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

    local decl_ok=0 decl_fail=0 decl_total=0 decl_err=0
    local decl_output=""
    if decl_output="$(list_declared_artifacts)"; then
        :
    else
        decl_err=1
    fi

    if [[ -n "${decl_output}" || ${decl_err} -ne 0 ]]; then
        echo "=== Verifying declared production/required artifacts against ${BUCKET_URI} ==="
    fi

    while IFS=$'\t' read -r d_id d_key d_path d_exp d_in_root; do
        [[ -z "${d_key}" ]] && continue
        decl_total=$((decl_total + 1))
        if [[ ! -f "${d_path}" ]]; then
            printf "[MISSING:LOCAL]  %-55s model=%s path=%s (in_scan_root=%s)\n" \
                "${d_key}" "${d_id}" "${d_path}" "${d_in_root}"
            decl_fail=$((decl_fail + 1))
            continue
        fi
        local dlsize drsize drmeta_sha dlhash
        dlsize="$(stat -c%s "${d_path}")"
        if [[ "${d_exp}" != "-1" && "${dlsize}" != "${d_exp}" ]]; then
            printf "[MISMATCH:LOCAL] %-55s local=%s expected=%s model=%s path=%s\n" \
                "${d_key}" "${dlsize}" "${d_exp}" "${d_id}" "${d_path}"
            decl_fail=$((decl_fail + 1))
            continue
        fi
        drsize="$(remote_size "${d_key}")"
        if [[ "${drsize}" == "-1" ]]; then
            printf "[MISSING:REMOTE] %-55s local=%s bytes model=%s path=%s (in_scan_root=%s)\n" \
                "${d_key}" "${dlsize}" "${d_id}" "${d_path}" "${d_in_root}"
            decl_fail=$((decl_fail + 1))
        elif [[ "${drsize}" != "${dlsize}" ]]; then
            printf "[MISMATCH:REMOTE] %-54s local=%s remote=%s model=%s path=%s\n" \
                "${d_key}" "${dlsize}" "${drsize}" "${d_id}" "${d_path}"
            decl_fail=$((decl_fail + 1))
        else
            drmeta_sha="$(remote_metadata_sha256 "${d_key}")"
            if [[ -n "${drmeta_sha}" ]]; then
                dlhash="$(local_content_hash "${d_path}")"
                if [[ "${dlhash}" == "${drmeta_sha}" ]]; then
                    printf "[OK:DECLARED:SHA] %-54s %12s bytes model=%s (in_scan_root=%s)\n" \
                        "${d_key}" "${dlsize}" "${d_id}" "${d_in_root}"
                    decl_ok=$((decl_ok + 1))
                else
                    printf "[CORRUPT:DECLARED] %-53s local=%s remote=%s model=%s\n" \
                        "${d_key}" "${dlhash:0:12}" "${drmeta_sha:0:12}" "${d_id}"
                    decl_fail=$((decl_fail + 1))
                fi
            elif [[ "${verify_sha}" == "1" ]]; then
                dlhash="$(local_content_hash "${d_path}")"
                drmeta_sha="$(remote_content_hash "${d_key}")"
                if [[ -n "${drmeta_sha}" && "${dlhash}" == "${drmeta_sha}" ]]; then
                    printf "[OK:DECLARED:SHA] %-54s %12s bytes model=%s (in_scan_root=%s)\n" \
                        "${d_key}" "${dlsize}" "${d_id}" "${d_in_root}"
                    decl_ok=$((decl_ok + 1))
                else
                    printf "[CORRUPT:DECLARED] %-53s local=%s remote=%s model=%s\n" \
                        "${d_key}" "${dlhash:0:12}" "${drmeta_sha:0:12}" "${d_id}"
                    decl_fail=$((decl_fail + 1))
                fi
            else
                printf "[OK:DECLARED]     %-54s %12s bytes model=%s (in_scan_root=%s)\n" \
                    "${d_key}" "${dlsize}" "${d_id}" "${d_in_root}"
                decl_ok=$((decl_ok + 1))
            fi
        fi
    done <<< "${decl_output}"

    local total_gb
    total_gb="$(python3 -c 'import sys; print(f"{int(sys.argv[1]) / (1024**3):.2f}")' "${total_bytes}")"
    echo "--------------------------------------------------------------------------"
    echo "Verified: ${ok}/${#files[@]} matched (${total_gb} GiB total), ${fail} failed."
    if [[ ${decl_total} -gt 0 || ${decl_err} -ne 0 ]]; then
        echo "Declared: ${decl_ok}/${decl_total} matched, ${decl_fail} failed, ${decl_err} declaration error(s)."
    fi
    if [[ ${fail} -ne 0 || ${decl_fail} -ne 0 || ${decl_err} -ne 0 ]]; then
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
