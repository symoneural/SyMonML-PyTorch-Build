SUMMARY = "Uvicorn: lightning-fast ASGI server"
HOMEPAGE = "https://www.uvicorn.org/"
SECTION = "devel/python"
LICENSE = "BSD-3-Clause"
LIC_FILES_CHKSUM = "file://LICENSE.md;md5=5c778842f66a649636561c423c0eec2e"

SRC_URI[sha256sum] = "ee9519c246a72b1c084cea8d3b44ed6026e78a4a309cbedae9c37e4cb9fbb175"

inherit pypi python_hatchling

RDEPENDS:${PN} += "\
    python3-click \
    python3-core \
    python3-h11 \
"
