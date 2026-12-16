SUMMARY = "Symon_ThinClient packagegroup: 100% stateless UI and TLS edge"
DESCRIPTION = "Installs the stateless web/edge runtime on Symon_ThinClient. \
Contains zero GPU drivers, zero CUDA libraries, zero models, and zero customer databases."
LICENSE = "MIT"

inherit packagegroup

RDEPENDS:${PN} = "\
    symon-thinclient \
    ca-certificates \
"
