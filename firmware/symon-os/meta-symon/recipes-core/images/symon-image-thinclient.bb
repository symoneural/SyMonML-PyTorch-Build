SUMMARY = "Symon_ThinClient rootfs image (100% stateless UI / web edge)"
DESCRIPTION = "Minimal bootable Linux image for the second PC (Symon_ThinClient). \
Holds zero customer data, zero GPU drivers, and forwards all runtime work to Symon_Server."
LICENSE = "MIT"

inherit core-image

IMAGE_INSTALL = "\
    packagegroup-core-boot \
    ${CORE_IMAGE_EXTRA_INSTALL} \
    packagegroup-symon-thinclient \
"

IMAGE_FEATURES += "ssh-server-openssh"
