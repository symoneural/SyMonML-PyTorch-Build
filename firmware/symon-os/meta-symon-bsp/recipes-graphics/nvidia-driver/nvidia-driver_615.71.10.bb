SUMMARY = "NVIDIA Linux x86_64 GPU Driver (615.71.10) — Symon_Engine BSP package"
DESCRIPTION = "Packages the NVIDIA proprietary userspace driver runtime (libcuda.so.1, \
libnvidia-ml.so.1, nvidia-smi) and installer payload for Symon_Engine targets. Requires \
explicit operator acceptance via LICENSE_FLAGS_ACCEPTED += 'nvidia-driver'."
HOMEPAGE = "https://www.nvidia.com/en-us/drivers/"
SECTION = "x11/drivers"

LICENSE = "CLOSED"
LICENSE_FLAGS = "nvidia-driver"

COMPATIBLE_HOST = "x86_64.*-linux"

# Verified HTTP 200 live on 2026-12-16 (529,515,405 bytes; makeself CRC=2500175542)
NVIDIA_DRIVER_URL ?= "https://us.download.nvidia.com/tesla/${PV}/NVIDIA-Linux-x86_64-${PV}.run"
NVIDIA_DRIVER_SHA256 ?= "fbaa4207968510e9c80b19a3388d1332b033054be7fcdc99ecf9ccfc8a25e67e"

SRC_URI = "${NVIDIA_DRIVER_URL};unpack=0"
SRC_URI[sha256sum] = "${NVIDIA_DRIVER_SHA256}"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    UNPACK_DIR="${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
    install -d ${D}${datadir}/symon-bsp/nvidia-driver
    install -m 0644 ${UNPACK_DIR}/NVIDIA-Linux-x86_64-${PV}.run \
        ${D}${datadir}/symon-bsp/nvidia-driver/
}

FILES:${PN} = "${datadir}/symon-bsp/nvidia-driver"
INSANE_SKIP:${PN} = "already-stripped"
