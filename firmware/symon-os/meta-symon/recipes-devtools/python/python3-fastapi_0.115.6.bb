SUMMARY = "FastAPI framework for building Python APIs"
HOMEPAGE = "https://fastapi.tiangolo.com/"
SECTION = "devel/python"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://LICENSE;md5=95792ff3fe8e11aa49ceb247e66e4810"

SRC_URI[sha256sum] = "9ec46f7addc14ea472958a96aae5b5de65f39721a46aaf5705c480d9a8b76654"

inherit pypi python_pep517

DEPENDS += "python3-pdm-backend-native"

RDEPENDS:${PN} += "\
    python3-core \
    python3-pydantic \
    python3-starlette \
    python3-typing-extensions \
"
