SUMMARY = "Symon_Server: stateful API boundary, auth, billing, and storage control plane"
DESCRIPTION = "Packages engine/api, engine/app, engine/storage, and shared helpers into \
/usr/libexec/symon-server. Persists accounts, billing, and shares strictly under \
/var/lib/symon/db and dispatches GPU compute/render jobs to Symon_Engine over CPP_BASE_URL."
HOMEPAGE = "https://symoneural.com"
SECTION = "symon"

LICENSE = "CLOSED"
LIC_FILES_CHKSUM = ""

inherit systemd

SRC_URI = "\
    file://server.conf.example \
    file://symon-server.service \
"

RDEPENDS:${PN} = "\
    python3-core \
    python3-fastapi \
    python3-uvicorn \
    python3-pydantic \
    python3-sqlite3 \
"

SYMON_SERVER_DIR = "${libexecdir}/symon-server"
SYSTEMD_SERVICE:${PN} = "symon-server.service"
SYSTEMD_AUTO_ENABLE ?= "enable"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${SYMON_SERVER_DIR}/engine \
               ${D}${SYMON_SERVER_DIR}/shared \
               ${D}${sysconfdir}/symon \
               ${D}${systemd_system_unitdir}

    cp -r ${SYMONSTACK_ROOT}/engine/api ${D}${SYMON_SERVER_DIR}/engine/
    cp -r ${SYMONSTACK_ROOT}/engine/app ${D}${SYMON_SERVER_DIR}/engine/
    cp -r ${SYMONSTACK_ROOT}/engine/storage ${D}${SYMON_SERVER_DIR}/engine/
    cp -r ${SYMONSTACK_ROOT}/shared/* ${D}${SYMON_SERVER_DIR}/shared/

    # Never bake runtime DBs or caches from the dev host into the OS rootfs
    rm -rf ${D}${SYMON_SERVER_DIR}/engine/api/data \
           ${D}${SYMON_SERVER_DIR}/engine/app/data \
           ${D}${SYMON_SERVER_DIR}/engine/storage/minio-data

    UNPACK_DIR="${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
    install -m 0640 ${UNPACK_DIR}/server.conf.example ${D}${sysconfdir}/symon/
    install -m 0644 ${UNPACK_DIR}/symon-server.service ${D}${systemd_system_unitdir}/
    sed -i -e "s,@SYMON_SERVER_DIR@,${SYMON_SERVER_DIR},g" \
           -e "s,@SYSCONFDIR@,${sysconfdir},g" \
           -e "s,@BINDIR@,${bindir},g" \
           ${D}${systemd_system_unitdir}/symon-server.service
}

FILES:${PN} = "\
    ${SYMON_SERVER_DIR} \
    ${sysconfdir}/symon/server.conf.example \
    ${systemd_system_unitdir}/symon-server.service \
"
CONFFILES:${PN} = "${sysconfdir}/symon/server.conf.example"
