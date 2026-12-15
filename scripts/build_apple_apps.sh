#!/usr/bin/env bash
# scripts/build_apple_apps.sh
# Builds separated arm64-apple-ios artifacts for BOTH:
#   1. SyMoNeuRaL (public customer app: portal/app/apple/Symoneural -> SyMoNeuRaL.ipa)
#   2. SymonControl (private admin app: portal/app/apple/SymonControl -> SymonControl-candidate.ipa)
# Preserves any existing /home/google/SymonBuilds/SymonControl.ipa untouched.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_ROOT="${SYMON_APPLE_BUILD_ROOT:-/home/google/SymonBuilds}"
WORK_APPLE="${BUILD_ROOT}/apple-split-src"
XDG_OVERLAY="${SYMON_XTOOL_XDG_OVERLAY:-${HOME}/.cache/symon-xtool-xdg}"
XTOOL_BIN="${XTOOL_BIN:-/usr/local/bin/xtool}"
SWIFT_BIN="${HOME}/.local/share/swiftly/toolchains/6.4.0/usr/bin"
CLANG_INC_DIR="${HOME}/.local/share/swiftly/toolchains/6.4.0/usr/lib/clang/21/include"
DARWIN_SDK="${HOME}/.config/swiftpm/swift-sdks/darwin.artifactbundle"

if [[ ! -d "${CLANG_INC_DIR}" || ! -d "${DARWIN_SDK}" ]]; then
    echo "ERROR: Swift 6.4 / Darwin SDK missing." >&2
    exit 1
fi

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

echo "=== 1. Building Public SyMoNeuRaL.ipa (com.symonsays.symoneural) ==="
cd "${WORK_APPLE}/Symoneural"
"${XTOOL_BIN}" dev build --ipa
PUB_IPA="$(find "${WORK_APPLE}/Symoneural" -maxdepth 3 -name "*.ipa" | head -n 1)"
if [[ -n "${PUB_IPA}" && -f "${PUB_IPA}" ]]; then
    cp -f "${PUB_IPA}" "${BUILD_ROOT}/SyMoNeuRaL.ipa"
    ls -lh "${BUILD_ROOT}/SyMoNeuRaL.ipa"
fi

echo "=== 2. Building Private SymonControl-candidate.ipa (com.symonsays.control) ==="
cd "${WORK_APPLE}/SymonControl"
"${XTOOL_BIN}" dev build --ipa
ADM_IPA="$(find "${WORK_APPLE}/SymonControl" -maxdepth 3 -name "*.ipa" | head -n 1)"
if [[ -n "${ADM_IPA}" && -f "${ADM_IPA}" ]]; then
    cp -f "${ADM_IPA}" "${BUILD_ROOT}/SymonControl-candidate.ipa"
    ls -lh "${BUILD_ROOT}/SymonControl-candidate.ipa"
fi
