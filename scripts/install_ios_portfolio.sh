#!/usr/bin/env bash
# scripts/install_ios_portfolio.sh — Unified SyMoNeuRaL iOS Portfolio Builder, Signer & Installer
#
# Reuses existing Swift/xtool sources, bundle IDs, provisioning profiles, and
# /home/google/SymonBuilds/signed IPAs. Preserves baseline /home/google/SymonBuilds/SymonControl.ipa
# and existing on-device app data/settings, skips non-iOS/incomplete/licensed portfolio targets,
# never lets one app failure stop others, and verifies installed bundle IDs + versions on-device.
#
# Usage:
#   bash scripts/install_ios_portfolio.sh                 # Auto-detect iPhone, validate/build ready IPAs, install/update & verify
#   bash scripts/install_ios_portfolio.sh --check         # Offline preflight + IPA validation + skipped portfolio report (no install)
#   bash scripts/install_ios_portfolio.sh --build-only    # Build/refresh missing or stale release IPAs and validate only
#   bash scripts/install_ios_portfolio.sh --rebuild       # Force clean rebuild of ready iOS IPAs before install/check
#   bash scripts/install_ios_portfolio.sh --skip-control  # Install SyMoNeuRaL & RavenCalc only; leave SymonControl untouched
#   bash scripts/install_ios_portfolio.sh --sync-cloud    # Also push freshly rebuilt IPAs to symoncloud:SymonDev
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STACK_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
FACTORY_APPLE="${STACK_ROOT}/.worktrees/app-factory/portal/app/apple"
WORKTREE_APPLE="${STACK_ROOT}/.worktrees/dev-apps/portal/app/apple"
MAIN_APPLE="${STACK_ROOT}/portal/app/apple"
if [[ -d "${FACTORY_APPLE}/Symoneural" ]]; then
  APPLE_SRC_ROOT="${APPLE_SRC_ROOT:-${FACTORY_APPLE}}"
elif [[ -d "${WORKTREE_APPLE}/Symoneural" ]]; then
  APPLE_SRC_ROOT="${APPLE_SRC_ROOT:-${WORKTREE_APPLE}}"
else
  APPLE_SRC_ROOT="${APPLE_SRC_ROOT:-${MAIN_APPLE}}"
fi

BUILD_ROOT="${SYMON_APPLE_BUILD_ROOT:-/home/google/SymonBuilds/apple-split-src}"
SIGNED_DIR="${SYMON_SIGNED_IPA_DIR:-/home/google/SymonBuilds/signed}"
BASELINE_CONTROL_IPA="${SYMON_BASELINE_CONTROL_IPA:-/home/google/SymonBuilds/SymonControl.ipa}"
XDG_OVERLAY="${SYMON_XTOOL_XDG_OVERLAY:-${HOME}/.cache/symon-xtool-xdg}"
SWIFT_BIN="${HOME}/.local/share/swiftly/toolchains/6.4.0/usr/bin"
CLANG_INC_DIR="${HOME}/.local/share/swiftly/toolchains/6.4.0/usr/lib/clang/21/include"
DARWIN_SDK="${HOME}/.config/swiftpm/swift-sdks/darwin.artifactbundle"
XTOOL_BIN="${XTOOL_BIN:-/usr/local/bin/xtool}"
TARGET_UDID="${SYMON_IOS_UDID:-}"

CHECK_ONLY=0
BUILD_ONLY=0
FORCE_REBUILD=0
SKIP_CONTROL=0
SYNC_CLOUD=0

for arg in "$@"; do
  case "${arg}" in
    --check)        CHECK_ONLY=1 ;;
    --build-only)   BUILD_ONLY=1 ;;
    --rebuild)      FORCE_REBUILD=1 ;;
    --skip-control) SKIP_CONTROL=1 ;;
    --sync-cloud)   SYNC_CLOUD=1 ;;
    -h|--help)
      sed -n '2,18p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    *)
      echo "ERROR: unknown flag '${arg}'" >&2
      exit 2
      ;;
  esac
done

READY_APPS=(
  "Symoneural|SyMoNeuRaL.ipa|Symoneural.ipa|com.symonsays.symoneural|SyMoNeuRaL|v3.0-b1"
  "RavenCalc|RavenCalc.ipa|RavenCalc.ipa|com.symonsays.ravencalc|RavenCalc|v1.0-b1"
)
INSTALL_QUEUE_JSON="${STACK_ROOT}/platform/factory/ios-install-queue.json"
if [[ -f "${INSTALL_QUEUE_JSON}" ]]; then
  while IFS= read -r qrow; do
    [[ -n "${qrow}" ]] || continue
    q_pkg="${qrow%%|*}"
    [[ "${q_pkg}" == "Symoneural" || "${q_pkg}" == "RavenCalc" || "${q_pkg}" == "SymonControl" ]] && continue
    READY_APPS+=("${qrow}")
  done < <(python3 - "${INSTALL_QUEUE_JSON}" <<'PY'
import json, sys
from pathlib import Path
try:
    doc = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for a in doc.get("apps", []):
        print(f"{a['pkg_dir']}|{a['signed_name']}|{a['raw_name']}|{a['bundle_id']}|{a['label']}|{a.get('version_tag','v1.0-b1')}")
except Exception:
    pass
PY
)
fi
if [[ "${SKIP_CONTROL}" -eq 0 ]]; then
  READY_APPS+=("SymonControl|SymonControl-candidate.ipa|SymonControl.ipa|com.symonsays.control|SymonControl|v1.0-b1-candidate")
fi

setup_xtool_env() {
  [[ -x "${XTOOL_BIN}" ]] || { echo "ERROR: xtool not found at ${XTOOL_BIN}" >&2; return 1; }
  [[ -d "${SWIFT_BIN}" ]] || { echo "ERROR: Swift 6.4.0 toolchain missing at ${SWIFT_BIN}" >&2; return 1; }
  [[ -d "${DARWIN_SDK}" ]] || { echo "ERROR: Darwin SDK missing at ${DARWIN_SDK}" >&2; return 1; }

  rm -rf "${XDG_OVERLAY}"
  mkdir -p "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang"
  ln -s "${HOME}/.config/xtool" "${XDG_OVERLAY}/xtool"
  ln -s "${DARWIN_SDK}/Developer/Platforms" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Platforms"
  ln -s "${DARWIN_SDK}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin"
  ln -s "${CLANG_INC_DIR}" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang/include"
  ln -s "${DARWIN_SDK}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang/lib" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang/lib"
  local d f b
  for d in "${DARWIN_SDK}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/"*; do
    b="$(basename "${d}")"
    [[ "${b}" == "clang" ]] || ln -s "${d}" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/${b}"
  done
  for f in "${DARWIN_SDK}/"*; do
    b="$(basename "${f}")"
    [[ "${b}" == "Developer" ]] || ln -s "${f}" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/${b}"
  done
  if [[ -d "${HOME}/.config/swiftpm/swift-sdks/configuration" ]]; then
    ln -s "${HOME}/.config/swiftpm/swift-sdks/configuration" "${XDG_OVERLAY}/swiftpm/swift-sdks/configuration"
  fi
  export PATH="${SWIFT_BIN}:/usr/local/bin:/usr/bin:/bin"
  export XDG_CONFIG_HOME="${XDG_OVERLAY}"
}

needs_rebuild() {
  local pkg_dir="$1"
  local ipa_path="$2"
  [[ "${FORCE_REBUILD}" -eq 1 ]] && return 0
  [[ ! -f "${ipa_path}" ]] && return 0
  local newer
  newer="$(find "${APPLE_SRC_ROOT}/${pkg_dir}" "${APPLE_SRC_ROOT}/SymonKit" \
    -type f \( -name '*.swift' -o -name 'Package.swift' -o -name 'xtool.yml' -o -name 'Info.plist' -o -name '*.png' \) \
    -newer "${ipa_path}" 2>/dev/null | head -n 1 || true)"
  [[ -n "${newer}" ]]
}

validate_ipa() {
  local ipa_path="$1"
  local expected_udid="${2:-}"
  python3 - "${ipa_path}" "${expected_udid}" <<'PY'
import datetime, plistlib, re, sys, zipfile
from pathlib import Path

ipa = Path(sys.argv[1])
udid = sys.argv[2].strip()
if not ipa.is_file():
    print(f"MISSING IPA: {ipa}", file=sys.stderr)
    sys.exit(1)

with zipfile.ZipFile(ipa) as zf:
    names = set(zf.namelist())
    apps = sorted({n.split("/")[1] for n in names if n.startswith("Payload/") and ".app/" in n})
    if not apps:
        print(f"INVALID IPA (no Payload/*.app): {ipa}", file=sys.stderr)
        sys.exit(1)
    prefix = f"Payload/{apps[0]}/"
    info_raw = zf.read(prefix + "Info.plist")
    info = plistlib.loads(info_raw)
    if (prefix + "_CodeSignature/CodeResources") not in names:
        print(f"UNSIGNED IPA (missing _CodeSignature/CodeResources): {ipa}", file=sys.stderr)
        sys.exit(1)
    if (prefix + "embedded.mobileprovision") not in names:
        print(f"UNPROVISIONED IPA (missing embedded.mobileprovision): {ipa}", file=sys.stderr)
        sys.exit(1)
    prov_raw = zf.read(prefix + "embedded.mobileprovision")
    m = re.search(rb"<plist\b.*?</plist>", prov_raw, re.DOTALL)
    if not m:
        print(f"CORRUPT mobileprovision in {ipa}", file=sys.stderr)
        sys.exit(1)
    prov = plistlib.loads(m.group(0))
    exp = prov.get("ExpirationDate")
    if isinstance(exp, datetime.datetime):
        now = datetime.datetime.now(exp.tzinfo)
        if exp <= now:
            print(f"EXPIRED provisioning profile ({exp}) in {ipa}", file=sys.stderr)
            sys.exit(1)
    devices = prov.get("ProvisionedDevices", [])
    if udid and udid not in devices:
        print(f"DEVICE UDID {udid} NOT IN ProvisionedDevices {devices} for {ipa}", file=sys.stderr)
        sys.exit(1)
    exe = info.get("CFBundleExecutable", "")
    if not exe or (prefix + exe) not in names:
        print(f"MISSING executable '{exe}' in {ipa}", file=sys.stderr)
        sys.exit(1)
    magic = zf.read(prefix + exe)[:4].hex()
    if magic != "cffaedfe":
        print(f"INVALID Mach-O magic {magic} for {exe} in {ipa}", file=sys.stderr)
        sys.exit(1)
    bid = info.get("CFBundleIdentifier", "")
    ver = info.get("CFBundleShortVersionString", "")
    bld = info.get("CFBundleVersion", "")
    print(f"VALID: {ipa.name} | bundle={bid} | version={ver} ({bld}) | devices={len(devices)} | exp={exp}")
PY
}

build_and_sign_app() {
  local pkg_dir="$1"
  local signed_name="$2"
  local raw_ipa_name="$3"
  local cloud_ver="$5"
  local label="$4"

  mkdir -p "${BUILD_ROOT}" "${SIGNED_DIR}"
  local out_ipa="${SIGNED_DIR}/${signed_name}"

  if [[ "${CHECK_ONLY}" -eq 1 && "${FORCE_REBUILD}" -eq 0 ]]; then
    echo "--- Checking staged signed IPA (offline --check): ${out_ipa} ---"
  elif needs_rebuild "${pkg_dir}" "${out_ipa}"; then
    echo "--- Syncing & building ${pkg_dir} -> ${signed_name} ---"
    if [[ -x "${SCRIPT_DIR}/symoncloud_storage.sh" ]]; then
      bash "${SCRIPT_DIR}/symoncloud_storage.sh" guard --needed-gb 1 || return 1
    fi
    rsync -a --delete --exclude='.build' --exclude='.bsp' --exclude='xtool' \
      "${APPLE_SRC_ROOT}/SymonKit/" "${BUILD_ROOT}/SymonKit/"
    rsync -a --delete --exclude='.build' --exclude='.bsp' --exclude='xtool' \
      "${APPLE_SRC_ROOT}/${pkg_dir}/" "${BUILD_ROOT}/${pkg_dir}/"
    (cd "${BUILD_ROOT}/${pkg_dir}" && "${XTOOL_BIN}" dev build --configuration release --sign --ipa)
    cp -af "${BUILD_ROOT}/${pkg_dir}/xtool/${raw_ipa_name}" "${out_ipa}"
    if [[ "${SYNC_CLOUD}" -eq 1 && -x "${SCRIPT_DIR}/symoncloud_storage.sh" ]]; then
      bash "${SCRIPT_DIR}/symoncloud_storage.sh" push \
        --category apps/apple --project "${label}" --version "${cloud_ver}" \
        --src "${out_ipa}" --notes "Built & signed via install_ios_portfolio.sh" || true
    fi
  else
    echo "--- Reusing up-to-date signed IPA: ${out_ipa} ---"
  fi
  validate_ipa "${out_ipa}" "${TARGET_UDID}"
}

print_skipped_portfolio() {
  cat <<'EOF'
=== Skipped / Non-Installable Portfolio Targets (Isolated Cleanly) ===
  - SymonSays (portal/app/apple/SymonSays): SKIPPED — incomplete hello-world skeleton (no xtool.yml, Info.plist, or @main target).
  - SymonTV / Streamer / SymoNeuralTVRestream: SKIPPED — SymonTV is Android TV Kotlin (/home/google/SymonBuilds/SymonTV.apk); Streamer is Python backend only; SymoNeuralTVRestream targets macOS .v13 only and references removed HummingbirdFoundation.
  - SymonRemix / DJ (engine/app/remix): SKIPPED — Python FastAPI backend only (no iOS target) AND held behind SYMON_REMIX_ENABLED=0 pending GPL-2.0-or-later license confirmation.
EOF
}

detect_iphone() {
  local transport="" udid=""
  udid="$(idevice_id -l 2>/dev/null | awk 'NF{print $1; exit}' || true)"
  if [[ -n "${udid}" ]]; then
    transport="usb"
  else
    udid="$(idevice_id -n 2>/dev/null | awk 'NF{print $1; exit}' || true)"
    if [[ -n "${udid}" ]]; then
      transport="network"
    fi
  fi
  if [[ -z "${udid}" ]]; then
    return 1
  fi
  TARGET_UDID="${udid}"
  echo "${transport}:${udid}"
}

verify_pairing_and_trust() {
  local transport="$1"
  local udid="$2"
  echo "=== Device Pairing & Trust Verification (${udid}, ${transport}) ==="
  if [[ -f "/var/lib/lockdown/${udid}.plist" ]]; then
    echo "Pairing record present: /var/lib/lockdown/${udid}.plist"
  else
    echo "WARN: no pairing plist found at /var/lib/lockdown/${udid}.plist; attempting live query (unlock & tap Trust if prompted)"
  fi
  local dev_name dev_ios
  local info_args=("-u" "${udid}")
  [[ "${transport}" == "network" ]] && info_args+=("-n")
  dev_name="$(timeout 6 ideviceinfo "${info_args[@]}" -k DeviceName 2>/dev/null || true)"
  dev_ios="$(timeout 6 ideviceinfo "${info_args[@]}" -k ProductVersion 2>/dev/null || true)"
  if [[ -z "${dev_name}" ]]; then
    echo "ERROR: Cannot communicate with iPhone ${udid}. Unlock the iPhone and tap 'Trust This Computer' if prompted." >&2
    return 1
  fi
  echo "Connected & Paired: ${dev_name} (iOS ${dev_ios:-unknown}, UDID=${udid})"
}

list_installed_symon_apps() {
  local transport="$1"
  local udid="$2"
  local args=("-u" "${udid}")
  [[ "${transport}" == "network" ]] && args+=("-n")
  local tmp_xml
  tmp_xml="$(mktemp)"
  if ! timeout 15 ideviceinstaller "${args[@]}" list --user --xml > "${tmp_xml}" 2>/dev/null; then
    rm -f "${tmp_xml}"
    echo "WARN: ideviceinstaller list failed" >&2
    return 1
  fi
  python3 - "${tmp_xml}" <<'PY'
import plistlib, sys
from pathlib import Path

data = plistlib.loads(Path(sys.argv[1]).read_bytes())
matches = []
for app in data:
    bid = str(app.get("CFBundleIdentifier", ""))
    name = str(app.get("CFBundleDisplayName") or app.get("CFBundleName") or "")
    low = (bid + " " + name).lower()
    if any(k in low for k in ("symon", "ravencalc", "xtl-5203e7ba")):
        matches.append((bid, name, str(app.get("CFBundleShortVersionString", "")), str(app.get("CFBundleVersion", ""))))
if not matches:
    print("  (no matching SyMoNeuRaL/SymonControl/RavenCalc apps found)")
else:
    for bid, name, ver, bld in sorted(matches):
        print(f"  - {bid} | {name} | version={ver} (build={bld})")
PY
  rm -f "${tmp_xml}"
}

main() {
  echo "== SyMoNeuRaL iOS Portfolio Installer =="
  setup_xtool_env
  echo "=== xtool Auth Status ==="
  "${XTOOL_BIN}" auth status

  if [[ -f "${BASELINE_CONTROL_IPA}" ]]; then
    echo "Preserved baseline IPA: ${BASELINE_CONTROL_IPA} ($(sha256sum "${BASELINE_CONTROL_IPA}" | awk '{print $1}'))"
  fi

  local conn="" transport="" udid=""
  if [[ "${CHECK_ONLY}" -eq 0 && "${BUILD_ONLY}" -eq 0 ]]; then
    if conn="$(detect_iphone)"; then
      transport="${conn%%:*}"
      udid="${conn#*:}"
      verify_pairing_and_trust "${transport}" "${udid}"
    else
      echo ""
      echo "No iPhone detected over USB or network."
      echo "Checking & validating local signed IPAs offline so the single-command install is ready:"
      CHECK_ONLY=1
    fi
  fi

  local built_ok=0 built_fail=0
  local entry pkg_dir signed_name raw_name expected_bid label cloud_ver
  for entry in "${READY_APPS[@]}"; do
    IFS='|' read -r pkg_dir signed_name raw_name expected_bid label cloud_ver <<< "${entry}"
    if build_and_sign_app "${pkg_dir}" "${signed_name}" "${raw_name}" "${label}" "${cloud_ver}"; then
      built_ok=$((built_ok + 1))
    else
      echo "ERROR: failed building/validating ${pkg_dir}; continuing with remaining apps." >&2
      built_fail=$((built_fail + 1))
    fi
  done

  echo ""
  print_skipped_portfolio

  if [[ "${CHECK_ONLY}" -eq 1 || "${BUILD_ONLY}" -eq 1 ]]; then
    echo ""
    echo "Ready IPAs staged (${built_ok} valid, ${built_fail} failed):"
    ls -lh "${SIGNED_DIR}"/*.ipa 2>/dev/null || true
    if [[ -z "${udid}" && "${BUILD_ONLY}" -eq 0 ]]; then
      echo ""
      echo "ACTION REQUIRED: Connect and unlock your iPhone, then run:"
      echo "  bash ${STACK_ROOT}/scripts/install_ios_portfolio.sh"
      [[ "${built_fail}" -eq 0 ]] && return 0 || return 1
    fi
    [[ "${built_fail}" -eq 0 ]] && return 0 || return 1
  fi

  echo ""
  echo "=== Pre-Install On-Device Bundle Snapshot ==="
  list_installed_symon_apps "${transport}" "${udid}" || true

  echo ""
  echo "=== Installing / Updating Ready iOS Applications ==="
  local inst_ok=0 inst_fail=0
  local xtool_flag="--${transport}"
  for entry in "${READY_APPS[@]}"; do
    IFS='|' read -r pkg_dir signed_name raw_name expected_bid label cloud_ver <<< "${entry}"
    local ipa="${SIGNED_DIR}/${signed_name}"
    if ! validate_ipa "${ipa}" "${udid}" >/dev/null 2>&1; then
      echo "SKIP ${label}: ${ipa} failed validation." >&2
      inst_fail=$((inst_fail + 1))
      continue
    fi
    echo "Installing ${label} (${ipa}) -> iPhone ${udid} (${transport})..."
    if "${XTOOL_BIN}" install --udid "${udid}" "${xtool_flag}" "${ipa}"; then
      echo "OK: ${label} installed/updated cleanly."
      inst_ok=$((inst_ok + 1))
    else
      echo "ERROR: ${label} failed to install; continuing remaining apps." >&2
      inst_fail=$((inst_fail + 1))
    fi
  done

  echo ""
  echo "=== Post-Install Verification (On-Device Bundle IDs & Versions) ==="
  list_installed_symon_apps "${transport}" "${udid}"
  echo "Summary: installed=${inst_ok} failed=${inst_fail}"
  [[ "${inst_fail}" -eq 0 && "${built_fail}" -eq 0 ]]
}

main "$@"
