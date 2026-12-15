# Copyright (c) SYMON SAYS LLC. Proprietary OpenWrt Package Recipe for BBB/S19k Pro.
include $(TOPDIR)/rules.mk

PKG_NAME:=symon-minerd-ctl
PKG_VERSION:=1.0.0
PKG_RELEASE:=1

PKG_LICENSE:=Proprietary
PKG_MAINTAINER:=Garrett <engineering@symoneural.com>

include $(INCLUDE_DIR)/package.mk

define Package/symon-minerd-ctl
  SECTION:=utils
  CATEGORY:=Symon Mining OS
  TITLE:=Symon ASIC Thermal Watchdog, PID Fan & Profile Control Daemon
  DEPENDS:=+libc +libm
endef

define Package/symon-minerd-ctl/description
  First-party C11 thermal watchdog, PID fan governor, PSU_PGOOD trip guard,
  and default-zero triple-gated developer-fee engine for BeagleBone / Antminer control boards.
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
	$(CP) ../../../../common/include $(PKG_BUILD_DIR)/
	$(CP) ../../../../common/src $(PKG_BUILD_DIR)/
endef

define Build/Compile
	$(TARGET_CC) $(TARGET_CFLAGS) -O2 -Wall -Wextra -Werror \
		-I$(PKG_BUILD_DIR)/include \
		$(PKG_BUILD_DIR)/src/symon_minerd_ctl.c \
		-lm -o $(PKG_BUILD_DIR)/symon-minerd-ctl
endef

define Package/symon-minerd-ctl/install
	$(INSTALL_DIR) $(1)/usr/bin
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/symon-minerd-ctl $(1)/usr/bin/symon-minerd-ctl
endef

$(eval $(call BuildPackage,symon-minerd-ctl))
