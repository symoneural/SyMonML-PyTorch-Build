#!/usr/bin/env bash
# Builds (and optionally signs + USB-installs) SymonControl.ipa using xtool + Darwin SDK
# inside /home/google/SymonBuilds/ so portal/app/apple/ stays free of .build/.ipa artifacts.
#
# Usage:
#   bash scripts/install_symoncontrol_ios.sh              # unsigned arm64-apple-ios .ipa build check
#   bash scripts/install_symoncontrol_ios.sh --install    # check Apple auth, sign, and push over USB to connected iPhone

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_ROOT="${SYMON_APPLE_BUILD_ROOT:-/home/google/SymonBuilds}"
WORK_APPLE="${BUILD_ROOT}/apple-src"
OUT_IPA="${BUILD_ROOT}/SymonControl.ipa"
XDG_OVERLAY="${SYMON_XTOOL_XDG_OVERLAY:-${HOME}/.cache/symon-xtool-xdg}"
XTOOL_BIN="${XTOOL_BIN:-/usr/local/bin/xtool}"
SWIFT_BIN="${HOME}/.local/share/swiftly/toolchains/6.4.0/usr/bin"
CLANG_INC_DIR="${HOME}/.local/share/swiftly/toolchains/6.4.0/usr/lib/clang/21/include"
DARWIN_SDK="${HOME}/.config/swiftpm/swift-sdks/darwin.artifactbundle"

INSTALL_MODE=0
if [[ "${1:-}" == "--install" ]]; then
    INSTALL_MODE=1
fi

if [[ ! -d "${CLANG_INC_DIR}" ]]; then
    echo "ERROR: Expected Swift 6.4.0 clang include dir missing: ${CLANG_INC_DIR}" >&2
    exit 1
fi
if [[ ! -d "${DARWIN_SDK}" ]]; then
    echo "ERROR: Darwin SDK missing at ${DARWIN_SDK} — run: xtool sdk" >&2
    exit 1
fi

# Refresh clean XDG overlay so Swift 6.4 clang headers pair cleanly with Darwin libclang_rt.ios.a
rm -rf "${XDG_OVERLAY}"
mkdir -p "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang"
ln -s "${HOME}/.config/xtool" "${XDG_OVERLAY}/xtool"
ln -s "${DARWIN_SDK}/Developer/Platforms" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Platforms"
ln -s "${DARWIN_SDK}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin"
ln -s "${CLANG_INC_DIR}" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang/include"
ln -s "${DARWIN_SDK}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang/lib" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/clang/lib"
for d in "${DARWIN_SDK}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/"*; do
    b="$(basename "${d}")"
    [[ "${b}" == "clang" ]] || ln -s "${d}" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/${b}"
done
for f in "${DARWIN_SDK}/"*; do
    b="$(basename "${f}")"
    [[ "${b}" == "Developer" ]] || ln -s "${f}" "${XDG_OVERLAY}/swiftpm/swift-sdks/darwin.artifactbundle/${b}"
done

mkdir -p "${BUILD_ROOT}"
rm -rf "${WORK_APPLE}"
cp -a "${REPO_ROOT}/portal/app/apple" "${WORK_APPLE}"

export PATH="${SWIFT_BIN}:${PATH}"
export XDG_CONFIG_HOME="${XDG_OVERLAY}"

cd "${WORK_APPLE}/SymonControl"
if [[ ${INSTALL_MODE} -eq 1 ]]; then
    echo "=== Checking Apple Developer Auth ==="
    if ! "${XTOOL_BIN}" auth status >/dev/null 2>&1; then
        echo "Apple Developer session expired or missing. Running interactive xtool auth login:"
        "${XTOOL_BIN}" auth login
    fi
    echo "=== Checking USB Devices (idevice_id / xtool devices) ==="
    "${XTOOL_BIN}" devices || true
    echo "=== Building, Signing, and Installing SymonControl onto USB iPhone ==="
    "${XTOOL_BIN}" dev run
else
    echo "=== Building arm64-apple-ios SymonControl.ipa in ${WORK_APPLE}/SymonControl ==="
    "${XTOOL_BIN}" dev build --ipa
    BUILT_IPA="$(find "${WORK_APPLE}/SymonControl" -maxdepth 3 -name "*.ipa" | head -n 1)"
    if [[ -n "${BUILT_IPA}" && -f "${BUILT_IPA}" ]]; then
        cp -f "${BUILT_IPA}" "${OUT_IPA}"
        ls -lh "${OUT_IPA}"
    fi
fi
