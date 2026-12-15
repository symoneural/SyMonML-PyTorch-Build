#!/usr/bin/env bash
# scripts/symoncloud_storage.sh — Unified SymonCloud 30 TB Development Storage Manager
#
# Prioritizes existing 30 TB `symoncloud:` rclone storage for all software development,
# research, binaries, ISOs, mining firmware, models, SDKs, and reports while enforcing:
#   1. Production Exclusion (never relocates/modifies live web, backend, DB, billing, Caddy, or MinIO)
#   2. Secret & Customer-Data Denylist (refuses keys, tokens, .env, certs, SQLite customer DBs)
#   3. Configurable Local Disk-Space Thresholds (exits 75 + creates pause sentinel if low space)
#   4. SHA-256 Transfer Verification & Recoverability (`restore-test`) + Searchable Catalog
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REMOTE="${SYMONCLOUD_REMOTE:-symoncloud}"
DEV_ROOT="${SYMONCLOUD_DEV_ROOT:-SymonDev}"
MOUNT_POINT="${SYMONCLOUD_MOUNT_POINT:-/home/google/symoncloud}"
PAUSE_FILE="${SYMONCLOUD_PAUSE_FILE:-/tmp/symoncloud-dev.paused}"
LOCAL_CATALOG_CACHE="${SYMONCLOUD_LOCAL_CATALOG:-/home/google/SymonBuilds/.symoncloud-catalog.json}"

# Configurable free-space safety thresholds (GiB)
MIN_FREE_HOME_GB="${SYMONCLOUD_MIN_FREE_HOME_GB:-25}"
MIN_FREE_ROOT_GB="${SYMONCLOUD_MIN_FREE_ROOT_GB:-15}"
MIN_FREE_TMP_GB="${SYMONCLOUD_MIN_FREE_TMP_GB:-10}"
MIN_FREE_CACHE_GB="${SYMONCLOUD_MIN_FREE_CACHE_GB:-20}"

VALID_CATEGORIES=(
  "apps/apple"
  "apps/android"
  "apps/desktop"
  "os/custom-linux-iso"
  "firmware/asic-mining"
  "models/datasets"
  "models/checkpoints"
  "models/exports"
  "repos/sdks-and-sources"
  "reports/test-and-audit"
)

usage() {
  cat <<'EOF'
Usage:
  symoncloud_storage.sh init
  symoncloud_storage.sh status
  symoncloud_storage.sh guard [--needed-gb N] [--require-cloud]
  symoncloud_storage.sh push --category <cat> --project <proj> --version <ver> --src <path> [--notes <txt>] [--dry-run]
  symoncloud_storage.sh verify [remote_subpath]
  symoncloud_storage.sh restore-test <remote_rel_path>
  symoncloud_storage.sh catalog

Categories:
  apps/apple | apps/android | apps/desktop | os/custom-linux-iso |
  firmware/asic-mining | models/datasets | models/checkpoints |
  models/exports | repos/sdks-and-sources | reports/test-and-audit
EOF
}

require_cmd() {
  local c="$1"
  command -v "${c}" >/dev/null 2>&1 || { echo "ERROR: required command '${c}' not found" >&2; exit 1; }
}

fs_free_gb() {
  local path="$1"
  [[ -e "${path}" ]] || { echo "-1"; return 0; }
  df -BG --output=avail "${path}" 2>/dev/null | tail -n 1 | tr -dc '0-9' || echo "-1"
}

check_production_exclusion() {
  local p
  p="$(realpath -m "$1" 2>/dev/null || echo "$1")"
  case "${p}" in
    /etc/caddy*|/var/lib/lockdown*|/MinIO*|/SymonCloud/cache*|/home/google/.config/symon*)
      echo "ERROR: PRODUCTION EXCLUSION blocked protected path: ${p}" >&2
      return 1
      ;;
    /home/google/SymonStack/engine/api/data*|/home/google/SymonStack/portal/web/dist*|/home/google/SymonStack/.venv*)
      echo "ERROR: PRODUCTION EXCLUSION blocked live service path: ${p}" >&2
      return 1
      ;;
  esac
  return 0
}

check_secret_hygiene() {
  local target="$1"
  python3 - "${target}" <<'PY'
import fnmatch, os, sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
deny_globs = [
    ".env", ".env.*", "*.env", "*.p8", "*.p12", "*.pfx", "*.pem", "*.key",
    "*.keystore", "*.jks", "*.sqlite", "*.sqlite3", "*.db", "*.db-wal",
    "id_rsa*", "id_ed25519*", "*lockdown*", "*credentials*", "*stripe*",
    "*twilio*", "auth.json", "XTLAuthToken", "XTLProvisioningInfo",
    "*secret*", "*password*", "customers*.json", "customers*.csv",
]
deny_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", ".ssh"}

def check_file(fp: Path) -> str | None:
    name = fp.name.lower()
    for pat in deny_globs:
        if fnmatch.fnmatch(name, pat.lower()):
            return f"secret/customer pattern '{pat}'"
    for part in fp.parts:
        if part.lower() in deny_dirs or "lockdown" in part.lower():
            return f"prohibited directory '{part}'"
    return None

if root.is_file():
    bad = check_file(root)
    if bad:
        print(f"SECURITY BLOCK: refusing upload of '{root}' ({bad})", file=sys.stderr)
        sys.exit(2)
elif root.is_dir():
    for dirpath, dirnames, filenames in os.walk(root):
        dp = Path(dirpath)
        for d in dirnames:
            if d in deny_dirs:
                print(f"SECURITY BLOCK: directory tree contains excluded dir '{dp / d}'", file=sys.stderr)
                sys.exit(2)
        for f in filenames:
            fp = dp / f
            bad = check_file(fp)
            if bad:
                print(f"SECURITY BLOCK: refusing upload containing '{fp}' ({bad})", file=sys.stderr)
                sys.exit(2)
else:
    print(f"ERROR: source path does not exist: {root}", file=sys.stderr)
    sys.exit(1)
PY
}

validate_category() {
  local cat="$1"
  local v
  for v in "${VALID_CATEGORIES[@]}"; do
    [[ "${v}" == "${cat}" ]] && return 0
  done
  echo "ERROR: invalid category '${cat}'. Valid: ${VALID_CATEGORIES[*]}" >&2
  return 1
}

cmd_guard() {
  local needed_gb=0
  local require_cloud=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --needed-gb) needed_gb="${2:-0}"; shift 2 ;;
      --require-cloud) require_cloud=1; shift ;;
      *) echo "ERROR: unknown guard arg: $1" >&2; exit 2 ;;
    esac
  done

  local home_gb root_gb tmp_gb cache_gb
  home_gb="$(fs_free_gb /home/google)"
  root_gb="$(fs_free_gb /)"
  tmp_gb="$(fs_free_gb /tmp)"
  cache_gb="$(fs_free_gb /SymonCloud)"

  local reasons=()
  if [[ "${home_gb}" -lt $((MIN_FREE_HOME_GB + needed_gb)) ]]; then
    reasons+=("/home free ${home_gb}G < required $((MIN_FREE_HOME_GB + needed_gb))G")
  fi
  if [[ "${root_gb}" -lt "${MIN_FREE_ROOT_GB}" ]]; then
    reasons+=("/ free ${root_gb}G < required ${MIN_FREE_ROOT_GB}G")
  fi
  if [[ "${tmp_gb}" -lt "${MIN_FREE_TMP_GB}" ]]; then
    reasons+=("/tmp free ${tmp_gb}G < required ${MIN_FREE_TMP_GB}G")
  fi
  if [[ "${cache_gb}" != "-1" && "${cache_gb}" -lt "${MIN_FREE_CACHE_GB}" ]]; then
    reasons+=("/SymonCloud free ${cache_gb}G < required ${MIN_FREE_CACHE_GB}G")
  fi
  if [[ "${require_cloud}" -eq 1 ]]; then
    if ! timeout 15 rclone lsd "${REMOTE}:" >/dev/null 2>&1; then
      reasons+=("rclone remote ${REMOTE}: unreachable")
    fi
  fi

  if [[ ${#reasons[@]} -gt 0 ]]; then
    {
      echo "timestamp=$(date -u -Is)"
      printf 'reason=%s\n' "${reasons[@]}"
    } > "${PAUSE_FILE}"
    echo "PAUSED: disk/cloud threshold guard triggered (${reasons[*]})" >&2
    exit 75
  fi
  rm -f "${PAUSE_FILE}"
  echo "GUARD OK: /home=${home_gb}G /=${root_gb}G /tmp=${tmp_gb}G /SymonCloud=${cache_gb}G (needed=+${needed_gb}G)"
}

cmd_status() {
  require_cmd rclone
  echo "=== SymonCloud Remote (${REMOTE}:) ==="
  timeout 15 rclone about "${REMOTE}:" || echo "WARN: rclone about timed out or unsupported"
  echo "=== Mount Health (${MOUNT_POINT}) ==="
  if mountpoint -q "${MOUNT_POINT}" 2>/dev/null; then
    df -h "${MOUNT_POINT}" | tail -n +1
  else
    echo "WARN: ${MOUNT_POINT} is not mounted (rclone remote still usable via rclone CLI)"
  fi
  echo "=== Local Filesystems ==="
  df -h / /home /tmp /SymonCloud /MinIO 2>/dev/null || true
  cmd_guard || true
}

cmd_init() {
  require_cmd rclone
  cmd_guard --require-cloud
  local c
  for c in "${VALID_CATEGORIES[@]}" "_catalog" "_catalog/sha256-manifests"; do
    rclone mkdir "${REMOTE}:${DEV_ROOT}/${c}"
  done
  local tmp_readme
  tmp_readme="$(mktemp)"
  cat > "${tmp_readme}" <<'EOF'
# SymonCloud Engineering Storage (`SymonDev`)

Primary long-term engineering repository (30 TB tier) for SyMoNeuRaL / Symon Says LLC.
Live production services (`symoneural.com`, SQLite DBs, Caddy, MinIO, `~/.config/symon`) remain on dedicated local hosts per Production Exclusion.

## Directory Layout
- `apps/apple/` — Signed/verified iOS & macOS IPAs and build manifests (no `.p8`/certs)
- `apps/android/` — Signed/verified APKs and AABs (no keystores)
- `apps/desktop/` — Windows and Linux application packages
- `os/custom-linux-iso/` — Custom Debian/Yocto Linux ISOs & rootfs archives
- `firmware/asic-mining/` — Antminer/XC7010 FPGA bitstreams, bootloaders & firmware builds
- `models/` — `datasets/`, `checkpoints/`, `exports/` (weights also mirrored in `SymonStack-MinIO-Backups`)
- `repos/sdks-and-sources/` — Clean repo snapshots, SDK bundles & source archives
- `reports/test-and-audit/` — Benchmarks, executive dashboards, audit & QA reports
- `_catalog/` — `catalog.json`, `CATALOG.md`, and `sha256-manifests/`
EOF
  rclone copyto "${tmp_readme}" "${REMOTE}:${DEV_ROOT}/README.md"
  rm -f "${tmp_readme}"
  echo "Initialized ${REMOTE}:${DEV_ROOT}/ hierarchy."
}

_render_catalog_md() {
  local cat_json="$1"
  local cat_md="$2"
  python3 - "${cat_json}" "${cat_md}" <<'PY'
import json, sys
from pathlib import Path

cat = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
items = sorted(cat.get("artifacts", []), key=lambda x: (x.get("category", ""), x.get("project", ""), x.get("version", ""), x.get("remote_path", "")))
lines = [
    "# SymonCloud Engineering Artifact Catalog (`SymonDev`)",
    "",
    f"- **Updated (UTC):** {cat.get('updated_utc', '')}",
    f"- **Remote Root:** `{cat.get('remote_root', '')}`",
    f"- **Total Cataloged Artifacts:** {len(items)}",
    "",
    "| Category | Project | Version | File | Bytes | SHA-256 (short) | Verified UTC |",
    "| --- | --- | --- | --- | ---: | --- | --- |",
]
for it in items:
    sha_short = str(it.get("sha256", ""))[:16]
    lines.append(
        f"| `{it.get('category','')}` | `{it.get('project','')}` | `{it.get('version','')}` | "
        f"`{it.get('filename','')}` | {it.get('bytes',0)} | `{sha_short}` | {it.get('verified_utc','')} |"
    )
lines.append("")
Path(sys.argv[2]).write_text("\n".join(lines), encoding="utf-8")
PY
}

_append_catalog_entry() {
  local tmp_cat="$1" cat="$2" proj="$3" ver="$4" fname="$5" fbytes="$6" lsha="$7" rpath="$8" notes="$9"
  python3 - "${tmp_cat}" "${cat}" "${proj}" "${ver}" "${fname}" "${fbytes}" "${lsha}" "${rpath}" "${notes}" <<'PY'
import datetime, json, sys
from pathlib import Path

cat_path = Path(sys.argv[1])
cat = json.loads(cat_path.read_text(encoding="utf-8"))
now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
entry = {
    "category": sys.argv[2],
    "project": sys.argv[3],
    "version": sys.argv[4],
    "filename": sys.argv[5],
    "bytes": int(sys.argv[6]),
    "sha256": sys.argv[7],
    "remote_path": sys.argv[8],
    "notes": sys.argv[9],
    "verified_utc": now,
}
artifacts = [a for a in cat.get("artifacts", []) if a.get("remote_path") != entry["remote_path"]]
artifacts.append(entry)
cat["artifacts"] = artifacts
cat["updated_utc"] = now
cat_path.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")
PY
}

_upload_and_verify_file() {
  local local_file="$1" dest_file="$2" tmp_cat="$3" cat="$4" proj="$5" ver="$6" rel_name="$7" rel_path="$8" notes="$9" tmp_manifest="${10}"
  local local_sha local_bytes remote_sha
  local_sha="$(sha256sum "${local_file}" | awk '{print $1}')"
  local_bytes="$(stat -c %s "${local_file}")"
  rclone copyto "${local_file}" "${dest_file}"
  remote_sha="$(rclone hashsum SHA-256 "${dest_file}" | awk 'NR==1{print $1}')"
  if [[ "${local_sha}" != "${remote_sha}" || -z "${remote_sha}" ]]; then
    echo "ERROR: SHA-256 mismatch for ${dest_file} (local=${local_sha} remote=${remote_sha})" >&2
    return 1
  fi
  printf '%s  %s\n' "${local_sha}" "${rel_path}" >> "${tmp_manifest}"
  _append_catalog_entry "${tmp_cat}" "${cat}" "${proj}" "${ver}" "${rel_name}" "${local_bytes}" "${local_sha}" "${rel_path}" "${notes}"
  echo "VERIFIED UPLOAD: ${dest_file} (sha256=${local_sha}, bytes=${local_bytes})"
}

cmd_push() {
  require_cmd rclone
  local cat="" proj="" ver="" src="" notes="" dry_run=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --category) cat="$2"; shift 2 ;;
      --project) proj="$2"; shift 2 ;;
      --version) ver="$2"; shift 2 ;;
      --src) src="$2"; shift 2 ;;
      --notes) notes="$2"; shift 2 ;;
      --dry-run) dry_run=1; shift ;;
      *) echo "ERROR: unknown push arg: $1" >&2; exit 2 ;;
    esac
  done
  [[ -n "${cat}" && -n "${proj}" && -n "${ver}" && -n "${src}" ]] || { usage; exit 2; }
  validate_category "${cat}"
  check_production_exclusion "${src}"
  check_secret_hygiene "${src}"
  cmd_guard --require-cloud

  local src_real
  src_real="$(realpath "${src}")"
  local dest_dir="${REMOTE}:${DEV_ROOT}/${cat}/${proj}/${ver}"
  local rel_prefix="${DEV_ROOT}/${cat}/${proj}/${ver}"

  if [[ "${dry_run}" -eq 1 ]]; then
    echo "DRY-RUN: would upload ${src_real} -> ${dest_dir}"
    if [[ -f "${src_real}" ]]; then
      rclone copyto --dry-run "${src_real}" "${dest_dir}/$(basename "${src_real}")"
    else
      rclone copy --dry-run "${src_real}" "${dest_dir}"
    fi
    return 0
  fi

  mkdir -p "$(dirname "${LOCAL_CATALOG_CACHE}")"
  local tmp_cat tmp_md tmp_manifest
  tmp_cat="$(mktemp)"
  tmp_md="$(mktemp)"
  tmp_manifest="$(mktemp)"
  if ! rclone copyto "${REMOTE}:${DEV_ROOT}/_catalog/catalog.json" "${tmp_cat}" >/dev/null 2>&1; then
    printf '{"schema_version":1,"remote_root":"%s:%s","updated_utc":"","artifacts":[]}\n' "${REMOTE}" "${DEV_ROOT}" > "${tmp_cat}"
  fi

  local verify_err=0
  if [[ -f "${src_real}" ]]; then
    local fname
    fname="$(basename "${src_real}")"
    _upload_and_verify_file "${src_real}" "${dest_dir}/${fname}" "${tmp_cat}" "${cat}" "${proj}" "${ver}" "${fname}" "${rel_prefix}/${fname}" "${notes}" "${tmp_manifest}" || verify_err=1
  else
    rclone copy "${src_real}" "${dest_dir}"
    while IFS= read -r -d '' f; do
      local rel
      rel="${f#${src_real}/}"
      _upload_and_verify_file "${f}" "${dest_dir}/${rel}" "${tmp_cat}" "${cat}" "${proj}" "${ver}" "${rel}" "${rel_prefix}/${rel}" "${notes}" "${tmp_manifest}" || verify_err=1
    done < <(find "${src_real}" -type f -print0 | sort -z)
  fi
  [[ "${verify_err}" -eq 0 ]] || { rm -f "${tmp_cat}" "${tmp_md}" "${tmp_manifest}"; exit 3; }

  _render_catalog_md "${tmp_cat}" "${tmp_md}"
  local mname="${cat//\//_}_${proj}_${ver}.sha256"
  rclone copyto "${tmp_manifest}" "${REMOTE}:${DEV_ROOT}/_catalog/sha256-manifests/${mname}"
  rclone copyto "${tmp_cat}" "${REMOTE}:${DEV_ROOT}/_catalog/catalog.json"
  rclone copyto "${tmp_md}" "${REMOTE}:${DEV_ROOT}/_catalog/CATALOG.md"
  cp -f "${tmp_cat}" "${LOCAL_CATALOG_CACHE}"
  rm -f "${tmp_cat}" "${tmp_md}" "${tmp_manifest}"
}

cmd_verify() {
  require_cmd rclone
  local sub="${1:-}"
  local tmp_cat
  tmp_cat="$(mktemp)"
  rclone copyto "${REMOTE}:${DEV_ROOT}/_catalog/catalog.json" "${tmp_cat}"
  local rc=0
  python3 - "${tmp_cat}" "${REMOTE}" "${sub}" <<'PY' || rc=$?
import json, subprocess, sys
from pathlib import Path

cat = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
remote, sub = sys.argv[2], sys.argv[3].strip("/")
items = cat.get("artifacts", [])
if sub:
    items = [a for a in items if sub in a.get("remote_path", "")]
if not items:
    print("NO_MATCHING_ARTIFACTS")
    sys.exit(0)
failed = 0
for a in items:
    rp = a["remote_path"]
    out = subprocess.check_output(["rclone", "hashsum", "SHA-256", f"{remote}:{rp}"], text=True)
    rsha = (out.strip().splitlines()[0].split()[0]) if out.strip() else ""
    if rsha == a["sha256"]:
        print(f"[OK:SHA256] {rp} ({a['bytes']} B)")
    else:
        print(f"[MISMATCH] {rp} expected={a['sha256']} actual={rsha}", file=sys.stderr)
        failed += 1
sys.exit(1 if failed else 0)
PY
  rm -f "${tmp_cat}"
  return "${rc}"
}

cmd_restore_test() {
  require_cmd rclone
  local rpath="${1:-}"
  [[ -n "${rpath}" ]] || { usage; exit 2; }
  rpath="${rpath#/}"
  [[ "${rpath}" == ${DEV_ROOT}/* ]] || rpath="${DEV_ROOT}/${rpath}"
  local tmp_cat tmp_dl expected actual
  tmp_cat="$(mktemp)"
  tmp_dl="$(mktemp)"
  rclone copyto "${REMOTE}:${DEV_ROOT}/_catalog/catalog.json" "${tmp_cat}"
  expected="$(python3 - "${tmp_cat}" "${rpath}" <<'PY'
import json, sys
from pathlib import Path
cat = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
for a in cat.get("artifacts", []):
    if a.get("remote_path") == sys.argv[2]:
        print(a.get("sha256", ""))
        sys.exit(0)
PY
)"
  rclone copyto "${REMOTE}:${rpath}" "${tmp_dl}"
  actual="$(sha256sum "${tmp_dl}" | awk '{print $1}')"
  rm -f "${tmp_cat}" "${tmp_dl}"
  if [[ -n "${expected}" && "${actual}" != "${expected}" ]]; then
    echo "RESTORE TEST FAILED: expected=${expected} actual=${actual}" >&2
    exit 3
  fi
  echo "RESTORE TEST OK: ${rpath} (sha256=${actual})"
}

cmd_catalog() {
  require_cmd rclone
  local tmp_md
  tmp_md="$(mktemp)"
  rclone copyto "${REMOTE}:${DEV_ROOT}/_catalog/CATALOG.md" "${tmp_md}"
  cat "${tmp_md}"
  rm -f "${tmp_md}"
}

case "${1:-}" in
  init)         shift; cmd_init "$@" ;;
  status)       shift; cmd_status "$@" ;;
  guard)        shift; cmd_guard "$@" ;;
  push)         shift; cmd_push "$@" ;;
  verify)       shift; cmd_verify "$@" ;;
  restore-test) shift; cmd_restore_test "$@" ;;
  catalog)      shift; cmd_catalog "$@" ;;
  *)            usage; exit 2 ;;
esac
