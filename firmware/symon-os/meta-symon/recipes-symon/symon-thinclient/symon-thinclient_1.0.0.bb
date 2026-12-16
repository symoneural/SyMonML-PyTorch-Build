SUMMARY = "Symon_ThinClient: stateless Flask/Waitress UI edge and static SPA"
DESCRIPTION = "Packages ONLY the stateless portal proxy (portal/flask_app.py), shared IPC \
helpers, static web bundle (/usr/share/symon/web), and hardened systemd/Caddy configs. \
Zero databases, zero GPU code, zero model weights."
HOMEPAGE = "https://symoneural.com"
SECTION = "symon"

LICENSE = "CLOSED"
LIC_FILES_CHKSUM = ""

inherit systemd

SRC_URI = "\
    file://Caddyfile.thinclient \
    file://thinclient.conf.example \
    file://symon-thinclient.service \
"

RDEPENDS:${PN} = "\
    python3-core \
    python3-flask \
    python3-waitress \
"

SYMON_THINCLIENT_DIR = "${libexecdir}/symon-thinclient"
SYMON_WEB_DIR = "${datadir}/symon/web"
SYSTEMD_SERVICE:${PN} = "symon-thinclient.service"
SYSTEMD_AUTO_ENABLE ?= "enable"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${SYMON_THINCLIENT_DIR}/portal \
               ${D}${SYMON_THINCLIENT_DIR}/shared \
               ${D}${SYMON_WEB_DIR} \
               ${D}${sysconfdir}/symon \
               ${D}${systemd_system_unitdir}

    install -m 0644 ${SYMONSTACK_ROOT}/portal/flask_app.py ${D}${SYMON_THINCLIENT_DIR}/portal/
    install -m 0644 ${SYMONSTACK_ROOT}/portal/PORT ${D}${SYMON_THINCLIENT_DIR}/portal/
    cp -r ${SYMONSTACK_ROOT}/shared/ipc ${D}${SYMON_THINCLIENT_DIR}/shared/

    if [ -d "${SYMONSTACK_ROOT}/portal/web/dist" ]; then
        cp -r ${SYMONSTACK_ROOT}/portal/web/dist/* ${D}${SYMON_WEB_DIR}/
    fi

    UNPACK_DIR="${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
    install -m 0644 ${UNPACK_DIR}/Caddyfile.thinclient ${D}${sysconfdir}/symon/
    install -m 0644 ${UNPACK_DIR}/thinclient.conf.example ${D}${sysconfdir}/symon/
    install -m 0644 ${UNPACK_DIR}/symon-thinclient.service ${D}${systemd_system_unitdir}/
    sed -i -e "s,@SYMON_THINCLIENT_DIR@,${SYMON_THINCLIENT_DIR},g" \
           -e "s,@SYMON_WEB_DIR@,${SYMON_WEB_DIR},g" \
           -e "s,@SYSCONFDIR@,${sysconfdir},g" \
           -e "s,@BINDIR@,${bindir},g" \
           ${D}${systemd_system_unitdir}/symon-thinclient.service
}

FILES:${PN} = "\
    ${SYMON_THINCLIENT_DIR} \
    ${SYMON_WEB_DIR} \
    ${sysconfdir}/symon \
    ${systemd_system_unitdir}/symon-thinclient.service \
"
CONFFILES:${PN} = "${sysconfdir}/symon/thinclient.conf.example ${sysconfdir}/symon/Caddyfile.thinclient"
