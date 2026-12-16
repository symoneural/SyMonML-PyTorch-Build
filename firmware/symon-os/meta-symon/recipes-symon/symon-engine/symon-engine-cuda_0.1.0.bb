SUMMARY = "Symon_Engine (first-party symon-cuda provider for Blackwell sm_120a)"
DESCRIPTION = "First-party Symon CUDA C++20/sm_120a inference engine (MXFP8 codec, \
4-partition VRAM arena, coalesced GEMV, RMSNorm/SwiGLU/RoPE) providing virtual/symon-engine. \
Select via PREFERRED_PROVIDER_virtual/symon-engine = 'symon-engine-cuda' in local.conf and \
iterate inside the Symon eSDK with `devtool modify symon-engine-cuda`."
HOMEPAGE = "https://symoneural.com"
SECTION = "symon"

LICENSE = "CLOSED"
LIC_FILES_CHKSUM = ""

PROVIDES = "virtual/symon-engine"
RPROVIDES:${PN} = "virtual/symon-engine"

SYMON_CUDA_SRC ?= "${SYMONSTACK_ROOT}/engine/cuda"
EXTERNALSRC ?= "${SYMON_CUDA_SRC}"
EXTERNALSRC_BUILD ?= "${WORKDIR}/build"
EXTERNALSRC_SYMLINKS = ""

inherit cmake systemd ptest externalsrc

DEPENDS = "cuda-runtime-redist"
RDEPENDS:${PN} = "cuda-runtime-redist"
RDEPENDS:${PN}-ptest += "${PN}"

SRC_URI = "\
    file://engine.conf.example \
    file://symon-engine.service \
    file://run-ptest \
"

SYMON_CUDA_ARCH ?= "120a"
EXTRA_OECMAKE = "\
    -DCMAKE_CUDA_ARCHITECTURES=${SYMON_CUDA_ARCH} \
    -DBUILD_TESTING=ON \
"

SYSTEMD_SERVICE:${PN} = "symon-engine.service"
SYSTEMD_AUTO_ENABLE ?= "disable"

python do_configure:prepend() {
    import os
    src = d.getVar("EXTERNALSRC") or ""
    if not os.path.isfile(os.path.join(src, "CMakeLists.txt")):
        bb.fatal(
            "symon-engine-cuda requires a valid CMake source tree at EXTERNALSRC=%s "
            "(expected engine/cuda/CMakeLists.txt)." % src
        )
}

do_install:append() {
    UNPACK_DIR="${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
    install -d ${D}${sysconfdir}/symon \
               ${D}${systemd_system_unitdir}

    install -m 0644 ${UNPACK_DIR}/engine.conf.example ${D}${sysconfdir}/symon/
    install -m 0644 ${UNPACK_DIR}/symon-engine.service ${D}${systemd_system_unitdir}/
    sed -i -e "s,@SYSCONFDIR@,${sysconfdir},g" \
           -e "s,@BINDIR@,${bindir},g" \
           ${D}${systemd_system_unitdir}/symon-engine.service
}

do_install_ptest() {
    UNPACK_DIR="${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
    install -m 0755 ${UNPACK_DIR}/run-ptest ${D}${PTEST_PATH}/run-ptest
}

FILES:${PN} = "\
    ${bindir}/symon-cuda-bench \
    ${libdir}/libsymon_cuda.so.* \
    ${sysconfdir}/symon/engine.conf.example \
    ${systemd_system_unitdir}/symon-engine.service \
"
FILES:${PN}-dev = "\
    ${includedir}/symon_cuda \
    ${libdir}/libsymon_cuda.so \
"
CONFFILES:${PN} = "${sysconfdir}/symon/engine.conf.example"
