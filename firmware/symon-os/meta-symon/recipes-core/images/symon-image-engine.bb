SUMMARY = "Symon_Engine rootfs image (dedicated GPU compute & render rack node)"
DESCRIPTION = "Bootable Linux image for a standalone GPU node running Symon_Engine \
(LLM text compute and/or diffusion image rendering). Expects model weights mounted at \
/var/lib/symon/models."
LICENSE = "MIT"

inherit core-image

IMAGE_INSTALL = "\
    packagegroup-core-boot \
    ${CORE_IMAGE_EXTRA_INSTALL} \
    packagegroup-symon-engine \
"

IMAGE_FEATURES += "ssh-server-openssh"
