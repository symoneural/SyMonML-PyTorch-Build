#!/usr/bin/env bash
# Toggle X11 display + OpenGL/EGL rendering between:
#   - compute : Xorg + KDE/Mesa render ONLY on AMD Radeon (PCI:2:0:0, DP-1-4 1920x1080).
#               RTX 5070 Ti (PCI:1:0:0) drops to ~0 MiB display VRAM (100% CUDA compute).
#   - normal  : Removes the override & restores /etc/environment for dual-monitor NVIDIA primary.
#
# Usage:
#   bash scripts/gpu-display-mode.sh status
#   sudo bash scripts/gpu-display-mode.sh compute [--restart]
#   sudo bash scripts/gpu-display-mode.sh normal  [--restart]
#
# Emergency rollback from TTY (Ctrl+Alt+F3):
#   sudo bash ~/SymonModelTraining/scripts/common/gpu-display-mode.sh normal --restart

set -euo pipefail

CONF_PATH="/etc/X11/xorg.conf.d/99-amd-compute-mode.conf"
ENV_PATH="/etc/environment"
ENV_BAK="/etc/environment.gpu-mode-normal.bak"
MODE="${1:-status}"
RESTART_FLAG="${2:-}"

case "$MODE" in
  status)
    if [[ -f "$CONF_PATH" ]]; then
      echo "Display mode: COMPUTE (AMD-only X11 + Mesa active)"
    else
      echo "Display mode: NORMAL (default NVIDIA primary dual-monitor)"
    fi
    ;;

  compute)
    if [[ $EUID -ne 0 ]]; then
      echo "Please run with sudo: sudo bash $0 compute [--restart]" >&2
      exit 1
    fi

    # 1. Point Xorg exclusively at AMD GPU (PCI:2:0:0) and stop Xorg from attaching NVIDIA
    cat << 'EOF' > "$CONF_PATH"
# Managed by scripts/gpu-display-mode.sh
# Runs X11 exclusively on the AMD GPU (PCI:2:0:0) so the RTX 5070 Ti (PCI:1:0:0)
# has ~0 MiB display VRAM and is 100% dedicated to CUDA compute.

Section "ServerFlags"
    Option "AutoAddGPU" "false"
EndSection

Section "Device"
    Identifier "AMD-Display"
    Driver     "modesetting"
    BusID      "PCI:2:0:0"
EndSection

Section "Screen"
    Identifier "AMD-Screen"
    Device     "AMD-Display"
EndSection

Section "ServerLayout"
    Identifier "AMD-Only-Layout"
    Screen     0 "AMD-Screen"
EndSection
EOF

    # 2. Back up /etc/environment once and override NVIDIA GLX/GBM vars so KDE/Qt/Electron
    #    render on AMD Mesa instead of opening GL contexts on the RTX 5070 Ti (fixes kwin crashes
    #    and drops RTX 5070 Ti desktop VRAM to ~0 MiB; CUDA/PyTorch is unaffected!)
    if [[ ! -f "$ENV_BAK" && -f "$ENV_PATH" ]]; then
      cp -a "$ENV_PATH" "$ENV_BAK"
    fi
    cat << 'EOF' > "$ENV_PATH"
# Managed by scripts/gpu-display-mode.sh (COMPUTE mode)
# Original saved at /etc/environment.gpu-mode-normal.bak
__GLX_VENDOR_LIBRARY_NAME=mesa
WLR_NO_HARDWARE_CURSORS=1
EOF

    echo "Enabled COMPUTE mode ($CONF_PATH + Mesa $ENV_PATH written)."
    echo "RTX 5070 Ti monitor sleeps; AMD monitor (1920x1080) drives KDE with Mesa OpenGL."
    if [[ "$RESTART_FLAG" == "--restart" ]]; then
      echo "Restarting sddm..."
      systemctl restart sddm
    else
      echo "Save any open work, then run: sudo systemctl restart sddm"
    fi
    ;;

  normal)
    if [[ $EUID -ne 0 ]]; then
      echo "Please run with sudo: sudo bash $0 normal [--restart]" >&2
      exit 1
    fi
    rm -f "$CONF_PATH"
    if [[ -f "$ENV_BAK" ]]; then
      mv -f "$ENV_BAK" "$ENV_PATH"
    fi
    echo "Restored NORMAL mode ($CONF_PATH removed, $ENV_PATH restored)."
    if [[ "$RESTART_FLAG" == "--restart" ]]; then
      echo "Restarting sddm..."
      systemctl restart sddm
    else
      echo "Save any open work, then run: sudo systemctl restart sddm"
    fi
    ;;

  *)
    echo "Usage: sudo bash $0 {status|compute|normal} [--restart]" >&2
    exit 1
    ;;
esac
