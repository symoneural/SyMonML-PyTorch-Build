SUMMARY = "Symon_Engine packagegroup: GPU text compute and image rendering"
DESCRIPTION = "Installs the swappable virtual/symon-engine provider plus minimal \
NVIDIA CUDA 13.4 runtime libraries. Colocated on Symon_Server today or flashed \
standalone onto dedicated GPU compute/render rack nodes later."
LICENSE = "MIT"

inherit packagegroup

RDEPENDS:${PN} = "\
    ${VIRTUAL-RUNTIME_symon-engine} \
    cuda-runtime-redist \
"
