SUMMARY = "SyMoNeuRaL Proprietary Mining Control & Thermal Safety Daemon"
DESCRIPTION = "First-party ASIC thermal/PSU/autotuning supervisor (default 0 bps dev fee)"
LICENSE = "Proprietary"
LIC_FILES_CHKSUM = "file://common/include/symon_minerd.h;beginline=1;endline=1;md5=d41d8cd98f00b204e9800998ecf8427e"

SRC_URI = "file://common/include/symon_minerd.h \
           file://common/src/symon_minerd_ctl.c"

S = "${WORKDIR}"

do_compile() {
    ${CC} ${CFLAGS} ${LDFLAGS} -O2 -Wall -Wextra -I${S}/common/include \
        ${S}/common/src/symon_minerd_ctl.c -lm -o symon-minerd-ctl
}

do_install() {
    install -d ${D}${bindir}
    install -m 0755 symon-minerd-ctl ${D}${bindir}/symon-minerd-ctl
}
