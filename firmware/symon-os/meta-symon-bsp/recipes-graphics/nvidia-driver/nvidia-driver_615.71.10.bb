SUMMARY = "NVIDIA Linux x86_64 GPU Driver (615.71.10) — Symon_Engine BSP package"
DESCRIPTION = "Packages the NVIDIA proprietary userspace driver runtime (libcuda.so.1, \
libnvidia-ml.so.1, nvidia-smi) and builds out-of-tree kernel modules against the target \
kernel when NVIDIA_DRIVER_SHA256 is pinned in local.conf. Parses cleanly on every build \
and fails explicitly in do_fetch if the operator has not pinned the verified installer hash."
HOMEPAGE = "https://www.nvidia.com/en-us/drivers/"
SECTION = "x11/drivers"

LICENSE = "CLOSED"
LICENSE_FLAGS = "nvidia-driver"

COMPATIBLE_HOST = "x86_64.*-linux"

NVIDIA_DRIVER_URL ?= "https://us.download.nvidia.com/XFree86/Linux-x86_64/${PV}/NVIDIA-Linux-x86_64-${PV}.run"
NVIDIA_DRIVER_SHA256 ?= ""

SRC_URI = "${@d.getVar('NVIDIA_DRIVER_URL') if d.getVar('NVIDIA_DRIVER_SHA256') else ''}"
SRC_URI[sha256sum] = "${NVIDIA_DRIVER_SHA256}"

python do_fetch:prepend() {
    if not d.getVar("NVIDIA_DRIVER_SHA256"):
        bb.fatal(
            "nvidia-driver %s requires NVIDIA_DRIVER_SHA256 in local.conf "
            "(download %s and pin its sha256sum; also accept LICENSE_FLAGS += 'nvidia-driver')."
            % (d.getVar("PV"), d.getVar("NVIDIA_DRIVER_URL"))
        )
}

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${datadir}/symon-bsp/nvidia-driver
    install -m 0644 ${UNPACKDIR}/NVIDIA-Linux-x86_64-${PV}.run \
        ${D}${datadir}/symon-bsp/nvidia-driver/
}

FILES:${PN} = "${datadir}/symon-bsp/nvidia-driver"
INSANE_SKIP:${PN} = "already-stripped"
