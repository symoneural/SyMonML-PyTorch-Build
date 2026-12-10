#!/usr/bin/env bash
# Toggle X11 display rendering on SYMON between:
#   - compute : Xorg renders ONLY on AMD Radeon R5 340 (PCI:2:0:0, 1002:6610) via modesetting.
#               NVIDIA GeForce RTX 5070 Ti (PCI:1:0:0, 10de:2c05) stays unbound from Xorg
#               with CUDA available and desktop display VRAM reclaimed.
#   - normal  : Removes the AMD-only Xorg override and restores the backed-up NVIDIA-primary
#               dual-monitor Xorg configuration bit-for-bit.
#   - status  : Reports saved Xorg config, active X11/GLX renderer, NVIDIA/CUDA VRAM, and
#               effective SDDM session without modifying anything.
#
# Never modifies /etc/environment, never forces Mesa globally, and never edits SDDM settings.
#
# Usage:
#   bash scripts/gpu_compute_mode.sh status
#   sudo bash scripts/gpu_compute_mode.sh compute [--restart]
#   sudo bash scripts/gpu_compute_mode.sh normal  [--restart]
#
# Emergency TTY rollback (Ctrl+Alt+F3):
#   sudo bash /home/google/SymonStack/scripts/gpu_compute_mode.sh normal --restart

set -euo pipefail

XORG_DIR="/etc/X11/xorg.conf.d"
CONF_NAME="99-amd-compute-mode.conf"
CONF_PATH="${XORG_DIR}/${CONF_NAME}"
BACKUP_DIR="/etc/X11/gpu-compute-mode.bak"
MANIFEST_PATH="${BACKUP_DIR}/manifest.sha256"

# Verified host PCI addresses and device IDs (SYMON: RTX 5070 Ti + AMD Radeon R5 340)
AMD_PCI_ADDR="0000:02:00.0"
AMD_BUS_ID="PCI:2:0:0"
AMD_VENDOR_HEX="0x1002"
AMD_DEVICE_HEX="0x6610"

NVIDIA_PCI_ADDR="0000:01:00.0"
NVIDIA_VENDOR_HEX="0x10de"
NVIDIA_DEVICE_HEX="0x2c05"

MODE="${1:-status}"
RESTART_FLAG="${2:-}"

if [[ $# -gt 2 ]]; then
  echo "Usage: sudo bash $0 {status|compute|normal} [--restart]" >&2
  exit 1
fi
if [[ -n "$RESTART_FLAG" && "$RESTART_FLAG" != "--restart" ]]; then
  echo "Unknown flag '$RESTART_FLAG'. Usage: sudo bash $0 {status|compute|normal} [--restart]" >&2
  exit 1
fi
if [[ "$MODE" == "status" && -n "$RESTART_FLAG" ]]; then
  echo "--restart is only valid with 'compute' or 'normal'." >&2
  exit 1
fi

require_root() {
  if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo: sudo bash $0 $MODE [--restart]" >&2
    exit 1
  fi
}

read_trimmed() {
  local path="$1"
  if [[ -r "$path" ]]; then
    tr -d '[:space:]' < "$path"
  fi
}

pci_driver_name() {
  local pci_addr="$1"
  local link="/sys/bus/pci/devices/${pci_addr}/driver"
  if [[ -L "$link" ]]; then
    basename "$(readlink -f "$link")"
  fi
}

verify_hardware() {
  local amd_sys="/sys/bus/pci/devices/${AMD_PCI_ADDR}"
  local nv_sys="/sys/bus/pci/devices/${NVIDIA_PCI_ADDR}"

  if [[ ! -d "$amd_sys" ]]; then
    echo "ERROR: Verified AMD GPU PCI device ${AMD_PCI_ADDR} not found." >&2
    exit 1
  fi
  local amd_v amd_d amd_drv
  amd_v="$(read_trimmed "${amd_sys}/vendor")"
  amd_d="$(read_trimmed "${amd_sys}/device")"
  amd_drv="$(pci_driver_name "$AMD_PCI_ADDR")"
  if [[ "$amd_v" != "$AMD_VENDOR_HEX" || "$amd_d" != "$AMD_DEVICE_HEX" ]]; then
    echo "ERROR: Unexpected PCI IDs at ${AMD_PCI_ADDR}: ${amd_v}:${amd_d} (expected ${AMD_VENDOR_HEX}:${AMD_DEVICE_HEX})." >&2
    exit 1
  fi
  if [[ "$amd_drv" != "amdgpu" ]]; then
    echo "ERROR: AMD GPU ${AMD_PCI_ADDR} is bound to '${amd_drv:-none}' instead of 'amdgpu'." >&2
    exit 1
  fi

  local connected_amd=0 status_file
  for status_file in "${amd_sys}"/drm/card*/card*-*/status; do
    [[ -r "$status_file" ]] || continue
    if [[ "$(read_trimmed "$status_file")" == "connected" ]]; then
      connected_amd=1
      break
    fi
  done
  if [[ $connected_amd -eq 0 ]]; then
    echo "ERROR: No connected display detected on AMD GPU ${AMD_PCI_ADDR}." >&2
    exit 1
  fi

  if [[ ! -f /usr/lib/xorg/modules/drivers/modesetting_drv.so ]]; then
    echo "ERROR: Xorg modesetting_drv.so not found." >&2
    exit 1
  fi

  if [[ ! -d "$nv_sys" ]]; then
    echo "ERROR: Verified NVIDIA GPU PCI device ${NVIDIA_PCI_ADDR} not found." >&2
    exit 1
  fi
  local nv_v nv_d nv_drv
  nv_v="$(read_trimmed "${nv_sys}/vendor")"
  nv_d="$(read_trimmed "${nv_sys}/device")"
  nv_drv="$(pci_driver_name "$NVIDIA_PCI_ADDR")"
  if [[ "$nv_v" != "$NVIDIA_VENDOR_HEX" || "$nv_d" != "$NVIDIA_DEVICE_HEX" ]]; then
    echo "ERROR: Unexpected PCI IDs at ${NVIDIA_PCI_ADDR}: ${nv_v}:${nv_d} (expected ${NVIDIA_VENDOR_HEX}:${NVIDIA_DEVICE_HEX})." >&2
    exit 1
  fi
  if [[ "$nv_drv" != "nvidia" ]]; then
    echo "ERROR: NVIDIA GPU ${NVIDIA_PCI_ADDR} is bound to '${nv_drv:-none}' instead of 'nvidia'." >&2
    exit 1
  fi
}

parse_ini_key() {
  local file="$1" section="$2" key="$3"
  [[ -r "$file" ]] || return 0
  awk -v sec="$section" -v k="$key" '
    BEGIN { in_sec = 0 }
    /^[[:space:]]*[;#]/ || /^[[:space:]]*$/ { next }
    /^[[:space:]]*\[/ {
      s = $0
      gsub(/^[[:space:]]*\[|\][[:space:]]*$/, "", s)
      in_sec = (s == sec)
      next
    }
    in_sec {
      line = $0
      sub(/[[:space:]]*$/, "", line)
      idx = index(line, "=")
      if (idx > 0) {
        lhs = substr(line, 1, idx - 1)
        rhs = substr(line, idx + 1)
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", lhs)
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", rhs)
        if (lhs == k) {
          print rhs
          exit
        }
      }
    }
  ' "$file"
}

sddm_session_report() {
  local autologin_sess="" autologin_user="" last_sess="" effective_sess="" effective_type="unknown"
  local f tmp_s tmp_u
  for f in /etc/sddm.conf /etc/sddm.conf.d/*.conf; do
    [[ -r "$f" ]] || continue
    tmp_s="$(parse_ini_key "$f" "Autologin" "Session")"
    tmp_u="$(parse_ini_key "$f" "Autologin" "User")"
    [[ -n "$tmp_s" ]] && autologin_sess="$tmp_s"
    [[ -n "$tmp_u" ]] && autologin_user="$tmp_u"
  done

  if [[ -r /var/lib/sddm/state.conf ]]; then
    last_sess="$(parse_ini_key /var/lib/sddm/state.conf "Last" "Session")"
  fi

  local autologin_valid=0
  if [[ -n "$autologin_sess" && -n "$autologin_user" ]]; then
    if [[ -f "/usr/share/xsessions/${autologin_sess}.desktop" || -f "$autologin_sess" ]]; then
      autologin_valid=1
      effective_sess="${autologin_sess}"
      effective_type="x11"
    elif [[ -f "/usr/share/wayland-sessions/${autologin_sess}.desktop" ]]; then
      autologin_valid=1
      effective_sess="${autologin_sess}"
      effective_type="wayland"
    fi
  fi

  if [[ -z "$effective_sess" && -n "$last_sess" ]]; then
    effective_sess="$(basename "$last_sess" .desktop)"
    if [[ "$last_sess" == /usr/share/wayland-sessions/* ]]; then
      effective_type="wayland"
    elif [[ "$last_sess" == /usr/share/xsessions/* || -f "/usr/share/xsessions/${effective_sess}.desktop" ]]; then
      effective_type="x11"
    fi
  fi

  if [[ -z "$effective_sess" ]] && command -v loginctl >/dev/null 2>&1; then
    local sid stype sdesk
    while read -r sid _rest; do
      [[ -n "$sid" ]] || continue
      stype="$(loginctl show-session "$sid" -p Type --value 2>/dev/null || true)"
      sdesk="$(loginctl show-session "$sid" -p Desktop --value 2>/dev/null || true)"
      if [[ "$stype" == "x11" || "$stype" == "wayland" ]]; then
        effective_type="$stype"
        effective_sess="${sdesk:-$stype}"
        break
      fi
    done < <(loginctl list-sessions --no-legend 2>/dev/null || true)
  fi

  local note=""
  if [[ -n "$autologin_sess" && $autologin_valid -eq 0 ]]; then
    note="autologin='${autologin_sess}' missing (greeter uses '${effective_sess:-unknown}')"
  elif [[ $autologin_valid -eq 1 ]]; then
    note="autologin='${effective_sess}' for user=${autologin_user}"
  else
    note="greeter last='${effective_sess:-unknown}'"
  fi

  echo "${effective_type}|${effective_sess:-unknown}|${note}"
}

saved_config_status() {
  local has_compute=0 has_normal_bak=0 other_confs=()
  [[ -f "$CONF_PATH" ]] && has_compute=1
  [[ -d "$BACKUP_DIR" ]] && has_normal_bak=1
  local f
  for f in "${XORG_DIR}"/*.conf; do
    [[ -e "$f" ]] || continue
    [[ "$(basename "$f")" == "$CONF_NAME" ]] && continue
    other_confs+=("$(basename "$f")")
  done

  if [[ $has_compute -eq 1 && ${#other_confs[@]} -eq 0 ]]; then
    echo "COMPUTE|AMD-only Xorg (${CONF_NAME} -> ${AMD_BUS_ID} modesetting; backup=${BACKUP_DIR})"
  elif [[ $has_compute -eq 0 && $has_normal_bak -eq 0 && ${#other_confs[@]} -gt 0 ]]; then
    echo "NORMAL|NVIDIA-primary (${other_confs[*]})"
  elif [[ $has_compute -eq 1 && ${#other_confs[@]} -gt 0 ]]; then
    echo "PARTIAL|${CONF_NAME} present alongside ${other_confs[*]}"
  else
    echo "CUSTOM|no ${CONF_NAME} and backup_dir=${has_normal_bak} (${other_confs[*]:-none})"
  fi
}

active_renderer_status() {
  local display_probe="${DISPLAY:-}"
  if [[ -z "$display_probe" && -S /tmp/.X11-unix/X0 ]]; then
    display_probe=":0"
  fi

  local glx_renderer="" glx_vendor="" providers=""
  if [[ -n "$display_probe" ]]; then
    if command -v glxinfo >/dev/null 2>&1; then
      local g_out
      g_out="$(DISPLAY="$display_probe" glxinfo -B 2>/dev/null || true)"
      glx_vendor="$(printf '%s\n' "$g_out" | awk -F': ' '/OpenGL vendor string:/{print $2; exit}')"
      glx_renderer="$(printf '%s\n' "$g_out" | awk -F': ' '/OpenGL renderer string:/{print $2; exit}')"
    fi
    if command -v xrandr >/dev/null 2>&1; then
      providers="$(DISPLAY="$display_probe" xrandr --listproviders 2>/dev/null || true)"
    fi
  fi

  local xlog_mode="unknown"
  if [[ -r /var/log/Xorg.0.log ]]; then
    if grep -q "glamor X acceleration enabled on AMD" /var/log/Xorg.0.log && grep -q "modeset(0): glamor initialized" /var/log/Xorg.0.log; then
      xlog_mode="AMD-modesetting"
    elif grep -q "NVIDIA(0): Creating default Display" /var/log/Xorg.0.log; then
      if grep -q "modeset(G0): glamor" /var/log/Xorg.0.log; then
        xlog_mode="NVIDIA-primary+AMD-ReversePRIME"
      else
        xlog_mode="NVIDIA-primary"
      fi
    fi
  fi

  if [[ -n "$glx_renderer" ]]; then
    if [[ "$glx_renderer" == *AMD* || "$glx_vendor" == *AMD* ]] && [[ "$providers" != *"NVIDIA-0"* ]]; then
      echo "AMD|${glx_renderer} (Xorg=${xlog_mode}; no NVIDIA X11 provider)"
    elif [[ "$glx_renderer" == *NVIDIA* || "$providers" == *"NVIDIA-0"* ]]; then
      echo "NVIDIA|${glx_renderer} (Xorg=${xlog_mode})"
    else
      echo "OTHER|${glx_renderer} (Xorg=${xlog_mode})"
    fi
  elif [[ "$xlog_mode" == "AMD-modesetting" ]]; then
    echo "AMD|Xorg.0.log=AMD modeset(0) glamor (no NVIDIA Screen 0)"
  elif [[ "$xlog_mode" == NVIDIA* ]]; then
    echo "NVIDIA|Xorg.0.log=${xlog_mode}"
  else
    echo "UNKNOWN|no live DISPLAY or readable Xorg.0.log"
  fi
}

nvidia_vram_status() {
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    echo "unavailable (nvidia-smi missing)"
    return 0
  fi
  local q
  q="$(nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader,nounits 2>/dev/null | head -n1 || true)"
  if [[ -z "$q" ]]; then
    echo "unavailable (driver not responding)"
    return 0
  fi
  local name used total apps
  IFS=',' read -r name used total <<< "$q"
  name="${name## }"; used="${used## }"; total="${total## }"
  apps="$(nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader 2>/dev/null | wc -l | tr -d ' ')"
  echo "${name} (${used}/${total} MiB VRAM used; compute_apps=${apps})"
}

write_amd_xorg_conf() {
  local tmp_file
  tmp_file="$(mktemp "${XORG_DIR}/.${CONF_NAME}.tmp.XXXXXX")"
  cat << EOF > "$tmp_file"
# Managed by scripts/gpu_compute_mode.sh (COMPUTE mode)
# Runs X11 exclusively on AMD Radeon R5 340 (${AMD_BUS_ID}, ${AMD_PCI_ADDR})
# via modesetting/glamor so NVIDIA RTX 5070 Ti (${NVIDIA_PCI_ADDR}) stays unbound
# from Xorg with CUDA available. Never touches /etc/environment.

Section "ServerFlags"
    Option "AutoAddGPU" "false"
    Option "AutoBindGPU" "false"
EndSection

Section "Device"
    Identifier "AMD-Display"
    Driver     "modesetting"
    BusID      "${AMD_BUS_ID}"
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
  chmod 0644 "$tmp_file"
  mv -f "$tmp_file" "$CONF_PATH"
}

backup_other_xorg_confs() {
  mkdir -p "$BACKUP_DIR"
  chmod 0755 "$BACKUP_DIR"
  touch "$MANIFEST_PATH"
  chmod 0644 "$MANIFEST_PATH"

  local f base bak_file digest
  for f in "${XORG_DIR}"/*.conf; do
    [[ -e "$f" ]] || continue
    base="$(basename "$f")"
    [[ "$base" == "$CONF_NAME" ]] && continue
    bak_file="${BACKUP_DIR}/${base}"
    if [[ -e "$bak_file" ]]; then
      # Idempotency guard: preserve the original backed-up config rather than overwriting it.
      rm -f "$f"
    else
      cp -a "$f" "$bak_file"
      digest="$(sha256sum "$bak_file" | awk '{print $1}')"
      if ! grep -q " ${base}\$" "$MANIFEST_PATH"; then
        echo "${digest}  ${base}" >> "$MANIFEST_PATH"
      fi
      rm -f "$f"
    fi
  done
}

restore_backed_up_xorg_confs() {
  if [[ ! -d "$BACKUP_DIR" ]]; then
    return 0
  fi

  local f base dst expected actual
  for f in "${BACKUP_DIR}"/*.conf; do
    [[ -e "$f" ]] || continue
    base="$(basename "$f")"
    dst="${XORG_DIR}/${base}"
    if [[ -f "$MANIFEST_PATH" ]]; then
      expected="$(awk -v b="$base" '$2 == b {print $1; exit}' "$MANIFEST_PATH")"
      if [[ -n "$expected" ]]; then
        actual="$(sha256sum "$f" | awk '{print $1}')"
        if [[ "$actual" != "$expected" ]]; then
          echo "ERROR: Backup checksum mismatch for ${f} (expected ${expected}, got ${actual})." >&2
          exit 1
        fi
      fi
    fi
    cp -a "$f" "$dst"
    if [[ -n "${expected:-}" ]]; then
      actual="$(sha256sum "$dst" | awk '{print $1}')"
      if [[ "$actual" != "$expected" ]]; then
        echo "ERROR: Restored checksum mismatch for ${dst}." >&2
        exit 1
      fi
    fi
    rm -f "$f"
  done
  rm -f "$MANIFEST_PATH"
  rmdir "$BACKUP_DIR" 2>/dev/null || true
}

case "$MODE" in
  status)
    IFS='|' read -r saved_state saved_detail <<< "$(saved_config_status)"
    IFS='|' read -r active_state active_detail <<< "$(active_renderer_status)"
    IFS='|' read -r sddm_type sddm_sess sddm_note <<< "$(sddm_session_report)"
    pending_note=""
    if [[ "$saved_state" == "COMPUTE" && "$active_state" == "NVIDIA" ]]; then
      pending_note=" [pending SDDM restart]"
    elif [[ "$saved_state" == "NORMAL" && "$active_state" == "AMD" ]]; then
      pending_note=" [pending SDDM restart]"
    fi
    echo "Saved config : ${saved_state} (${saved_detail})${pending_note}"
    echo "Active render: ${active_state} (${active_detail})"
    echo "CUDA / VRAM  : $(nvidia_vram_status)"
    echo "SDDM session : ${sddm_sess} (${sddm_type}; ${sddm_note})"
    ;;

  compute)
    require_root
    verify_hardware
    IFS='|' read -r sddm_type sddm_sess sddm_note <<< "$(sddm_session_report)"
    if [[ "$sddm_type" == "wayland" ]]; then
      echo "ERROR: Effective SDDM session '${sddm_sess}' is Wayland; refusing X11 compute switch." >&2
      exit 1
    fi
    if [[ -f /etc/environment.gpu-mode-normal.bak ]]; then
      echo "WARNING: Legacy /etc/environment.gpu-mode-normal.bak exists; leaving /etc/environment untouched." >&2
    fi
    backup_other_xorg_confs
    write_amd_xorg_conf
    echo "Staged COMPUTE mode (AMD-only Xorg ${AMD_BUS_ID}, /etc/environment untouched)."
    echo "SDDM check : ${sddm_sess} (${sddm_type}; ${sddm_note})"
    echo "Rollback   : sudo bash $(readlink -f "$0") normal --restart"
    if [[ "$RESTART_FLAG" == "--restart" ]]; then
      echo "Restarting sddm..."
      systemctl restart sddm
    else
      echo "Save any open work, then run: sudo systemctl restart sddm"
    fi
    ;;

  normal)
    require_root
    IFS='|' read -r sddm_type sddm_sess sddm_note <<< "$(sddm_session_report)"
    rm -f "$CONF_PATH"
    restore_backed_up_xorg_confs
    local_has_conf=0
    for f in "${XORG_DIR}"/*.conf; do
      [[ -e "$f" ]] && local_has_conf=1 && break
    done
    if [[ $local_has_conf -eq 0 ]]; then
      echo "WARNING: ${XORG_DIR} has no active *.conf after restore; Xorg will auto-configure NVIDIA if primary." >&2
    fi
    echo "Restored NORMAL mode (${CONF_NAME} removed, original Xorg config restored; /etc/environment untouched)."
    echo "SDDM check : ${sddm_sess} (${sddm_type}; ${sddm_note})"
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
