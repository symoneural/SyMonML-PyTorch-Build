SUMMARY = "Symon_Engine (llama.cpp provider) — GPU text compute & optional image render"
DESCRIPTION = "Provides virtual/symon-engine for v1 Symon_Server and dedicated GPU rack \
nodes using llama.cpp CUDA binaries. Reads model weights strictly from /var/lib/symon/models \
so switching to symon-engine-cuda later requires changing only PREFERRED_PROVIDER_virtual/symon-engine."
HOMEPAGE = "https://symoneural.com"
SECTION = "symon"

LICENSE = "MIT"
LIC_FILES_CHKSUM = ""

PROVIDES = "virtual/symon-engine"

inherit systemd

SRC_URI = "\
    file://engine.conf.example \
    file://symon-engine.service \
    file://symon-engine-render.service \
"

RDEPENDS:${PN} = "cuda-runtime-redist"

SYSTEMD_SERVICE:${PN} = "symon-engine.service"
SYSTEMD_AUTO_ENABLE ?= "enable"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${bindir} \
               ${D}${sysconfdir}/symon \
               ${D}${systemd_system_unitdir}

    if [ -x "${SYMONSTACK_ROOT}/engine/cpp/build/bin/llama-server" ]; then
        install -m 0755 ${SYMONSTACK_ROOT}/engine/cpp/build/bin/llama-server ${D}${bindir}/symon-engine-llm
    fi
    if [ -x "${SYMONSTACK_ROOT}/engine/cpp/build/bin/symon-stdio" ]; then
        install -m 0755 ${SYMONSTACK_ROOT}/engine/cpp/build/bin/symon-stdio ${D}${bindir}/symon-stdio
    fi

    UNPACK_DIR="${@d.getVar('UNPACKDIR') or d.getVar('WORKDIR')}"
    install -m 0644 ${UNPACK_DIR}/engine.conf.example ${D}${sysconfdir}/symon/
    install -m 0644 ${UNPACK_DIR}/symon-engine.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${UNPACK_DIR}/symon-engine-render.service ${D}${systemd_system_unitdir}/
    sed -i -e "s,@SYSCONFDIR@,${sysconfdir},g" \
           -e "s,@BINDIR@,${bindir},g" \
           ${D}${systemd_system_unitdir}/symon-engine.service \
           ${D}${systemd_system_unitdir}/symon-engine-render.service
}

FILES:${PN} = "\
    ${bindir}/symon-engine-llm \
    ${bindir}/symon-stdio \
    ${sysconfdir}/symon/engine.conf.example \
    ${systemd_system_unitdir}/symon-engine.service \
    ${systemd_system_unitdir}/symon-engine-render.service \
"
CONFFILES:${PN} = "${sysconfdir}/symon/engine.conf.example"
INSANE_SKIP:${PN} = "already-stripped"
