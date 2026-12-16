SUMMARY = "Symon_Server rootfs image (API, accounts, billing, storage)"
DESCRIPTION = "Bootable Linux image for Symon_Server. Colocates packagegroup-symon-engine \
by default (SYMON_COLOCATE_ENGINE = '1') for two-machine deployments; set \
SYMON_COLOCATE_ENGINE = '0' when Symon_Engine moves onto a dedicated GPU compute rack."
LICENSE = "MIT"

inherit core-image

SYMON_COLOCATE_ENGINE ?= "1"

IMAGE_INSTALL = "\
    packagegroup-core-boot \
    ${CORE_IMAGE_EXTRA_INSTALL} \
    packagegroup-symon-server \
    ${@'packagegroup-symon-engine' if d.getVar('SYMON_COLOCATE_ENGINE') == '1' else ''} \
"

IMAGE_FEATURES += "ssh-server-openssh"
