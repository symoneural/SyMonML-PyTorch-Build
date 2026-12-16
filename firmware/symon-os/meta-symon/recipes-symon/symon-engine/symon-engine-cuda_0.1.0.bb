SUMMARY = "Symon_Engine (first-party symon-cuda provider for Blackwell sm_120a)"
DESCRIPTION = "First-party Symon CUDA inference engine slot providing virtual/symon-engine. \
Select via PREFERRED_PROVIDER_virtual/symon-engine = 'symon-engine-cuda' in local.conf and \
develop iteratively inside the Symon eSDK with `devtool modify symon-engine-cuda`."
HOMEPAGE = "https://symoneural.com"
SECTION = "symon"

LICENSE = "CLOSED"
LIC_FILES_CHKSUM = ""

PROVIDES = "virtual/symon-engine"
RPROVIDES:${PN} = "virtual/symon-engine"

inherit cmake systemd

DEPENDS = "cuda-runtime-redist"
RDEPENDS:${PN} = "cuda-runtime-redist"

SRC_URI = "\
    file://engine.conf.example \
    file://symon-engine.service \
"

SYMON_CUDA_ARCH ?= "120a"
EXTRA_OECMAKE = "-DCMAKE_CUDA_ARCHITECTURES=${SYMON_CUDA_ARCH}"

SYSTEMD_SERVICE:${PN} = "symon-engine.service"
SYSTEMD_AUTO_ENABLE ?= "disable"

python do_fetch:prepend() {
    if not d.getVar("EXTERNALSRC"):
        bb.fatal(
            "symon-engine-cuda is an in-development first-party engine slot. "
            "Use `devtool modify symon-engine-cuda` inside the Symon eSDK or set EXTERNALSRC "
            "to your symon-cuda CMake source tree; keep PREFERRED_PROVIDER_virtual/symon-engine = "
            "'symon-engine-llamacpp' for v1 builds."
        )
}
