SUMMARY = "Minimal NVIDIA CUDA 13.4.3 runtime libraries (libcudart, libcublas, libcublasLt)"
DESCRIPTION = "Per-component NVIDIA CUDA 13.4.3 redistributables fetched directly from \
developer.download.nvidia.com using verified redistrib_13.4.3.json SHA-256 checksums. \
Installs only the three shared libraries linked by Symon_Engine (symon-stdio / symon-cuda) \
instead of a multi-gigabyte monolithic CUDA installer."
HOMEPAGE = "https://developer.nvidia.com/cuda-downloads"
SECTION = "libs"

LICENSE = "CLOSED"
LICENSE_FLAGS = "nvidia-cuda"

COMPATIBLE_HOST = "x86_64.*-linux"

CUDART_VER = "13.4.92"
CUBLAS_VER = "13.8.0.4"
CUDA_REDIST_BASE = "https://developer.download.nvidia.com/compute/cuda/redist"

SRC_URI = "\
    ${CUDA_REDIST_BASE}/cuda_cudart/linux-x86_64/cuda_cudart-linux-x86_64-${CUDART_VER}-archive.tar.xz;name=cudart;subdir=cuda-redist \
    ${CUDA_REDIST_BASE}/libcublas/linux-x86_64/libcublas-linux-x86_64-${CUBLAS_VER}-archive.tar.xz;name=cublas;subdir=cuda-redist \
"

# Verified against https://developer.download.nvidia.com/compute/cuda/redist/redistrib_13.4.3.json
SRC_URI[cudart.sha256sum] = "0ac5dbc538d04e9983bc493b410cce4b459e1ee9f5f6654b6464ef7b3e14a8b5"
SRC_URI[cublas.sha256sum] = "bd6ffcce561672da6abb928214a6694f392741e7d1e2d7dfde0da4bd651706b6"

# Support both scarthgap (WORKDIR) and styhead+/wrynose/blacksail (UNPACKDIR)
CUDA_UNPACK_ROOT = "${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
S = "${CUDA_UNPACK_ROOT}/cuda-redist"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${libdir} ${D}${includedir}/cuda

    # Install only the runtime SONAMEs linked by symon-engine:
    # libcudart.so.13, libcublas.so.13, libcublasLt.so.13
    cp -a ${S}/cuda_cudart-linux-x86_64-${CUDART_VER}-archive/lib/libcudart.so* ${D}${libdir}/
    cp -a ${S}/libcublas-linux-x86_64-${CUBLAS_VER}-archive/lib/libcublas.so* ${D}${libdir}/
    cp -a ${S}/libcublas-linux-x86_64-${CUBLAS_VER}-archive/lib/libcublasLt.so* ${D}${libdir}/

    # Headers stay strictly in ${PN}-dev for eSDK / symon-cuda compilation
    cp -a ${S}/cuda_cudart-linux-x86_64-${CUDART_VER}-archive/include/* ${D}${includedir}/cuda/
    cp -a ${S}/libcublas-linux-x86_64-${CUBLAS_VER}-archive/include/* ${D}${includedir}/cuda/
}

FILES:${PN} = "\
    ${libdir}/libcudart.so.13* \
    ${libdir}/libcublas.so.13* \
    ${libdir}/libcublasLt.so.13* \
"
FILES:${PN}-dev = "\
    ${libdir}/libcudart.so \
    ${libdir}/libcublas.so \
    ${libdir}/libcublasLt.so \
    ${includedir}/cuda \
"

# Prebuilt proprietary NVIDIA ELF libraries
INSANE_SKIP:${PN} = "already-stripped ldflags dev-so"
INHIBIT_PACKAGE_STRIP = "1"
INHIBIT_PACKAGE_DEBUG_SPLIT = "1"
