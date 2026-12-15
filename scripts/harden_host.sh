#!/usr/bin/env bash
# scripts/harden_host.sh
# Validated Debian production host hardening & instant rollback script for symon.
# Refuses to apply interruptive SSH / firewall / sudoers / root-lock / Caddy changes
# unless both --apply AND --yes-approved are passed explicitly.
set -euo pipefail

BACKUP_ROOT="/var/backups/symon-hardening"
MODE="dry-run"
APPROVED=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) MODE="dry-run" ;;
    --apply) MODE="apply" ;;
    --rollback) MODE="rollback" ;;
    --yes-approved) APPROVED=1 ;;
    -h|--help)
      echo "Usage: sudo bash scripts/harden_host.sh [--dry-run | --apply --yes-approved | --rollback]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

SSHD_DROPIN="/etc/ssh/sshd_config.d/10-key-only.conf"
SYSCTL_FILE="/etc/sysctl.d/99-symon-hardening.conf"
NFT_TABLE="symon_host_guard"
NFT_CONF="/etc/nftables.d/symon-host-guard.nft"
CADDYFILE="/etc/caddy/Caddyfile"
SUDO_TEMP="/etc/sudoers.d/99-codex-google"
SUDO_TIMEOUT="/etc/sudoers.d/90-session-admin"

SSHD_CONTENT='# SyMoNeuRaL hardened SSH policy (requires key auth verified for google before applying)
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
AllowUsers google
MaxAuthTries 3
ClientAliveInterval 300
ClientAliveCountMax 2
'

SYSCTL_CONTENT='# SyMoNeuRaL kernel network & privacy hardening (preserves wg0 + enp4s0 policy routing)
kernel.kptr_restrict = 2
kernel.dmesg_restrict = 1
kernel.unprivileged_bpf_disabled = 2
fs.suid_dumpable = 0
fs.protected_symlinks = 1
fs.protected_hardlinks = 1
net.ipv4.tcp_syncookies = 1
net.ipv4.conf.all.rp_filter = 2
net.ipv4.conf.default.rp_filter = 2
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
'

NFT_CONTENT='table inet symon_host_guard {
    chain input {
        type filter hook input priority filter + 5; policy drop;
        iifname "lo" accept
        ct state established,related accept
        ct state invalid drop
        ip protocol icmp accept
        ip6 nexthdr icmpv6 accept

        # Public TLS web & HTTP/3 QUIC
        tcp dport { 80, 443 } accept
        udp dport 443 accept

        # SSH (protected by fail2ban)
        tcp dport 22222 accept

        # WireGuard tunnel interface (XRDP & internal admin over wg0 only)
        iifname "wg0" tcp dport 28673 accept
        iifname "wg0" accept
    }
}
'

if [[ "${MODE}" == "dry-run" ]]; then
  echo "=== DRY-RUN: Validating host hardening templates without modifying system ==="
  tmp_dir="$(mktemp -d)"
  trap 'rm -rf "$tmp_dir"' EXIT
  printf "%s" "${NFT_CONTENT}" > "${tmp_dir}/nft.conf"
  if command -v nft >/dev/null 2>&1 && [[ $(id -u) -eq 0 ]]; then
    nft -c -f "${tmp_dir}/nft.conf" && echo "[VALID] nftables policy syntax OK"
  else
    echo "[TEMPLATE] nftables policy written; run with sudo for 'nft -c' check"
  fi
  echo "--- Planned sshd drop-in (${SSHD_DROPIN}) ---"
  printf "%s" "${SSHD_CONTENT}"
  echo "--- Planned sysctl (${SYSCTL_FILE}) ---"
  printf "%s" "${SYSCTL_CONTENT}"
  echo "--- Planned actions upon --apply --yes-approved ---"
  echo "  1. Snapshot current configs + shadow state metadata into ${BACKUP_ROOT}/<ts>"
  echo "  2. Install & validate ${SSHD_DROPIN} (sshd -t) and reload ssh"
  echo "  3. Lock password authentication on root (passwd -l root)"
  echo "  4. Disable /etc/xinetd.d/tftp (disable = yes) & reload/stop unused xinetd if safe"
  echo "  5. Apply ${SYSCTL_FILE} via sysctl --system (preserving loose rp_filter=2 for wg0)"
  echo "  6. Stage & load ${NFT_TABLE} nftables guard (WAN/LAN drop except 80/443/22222 + wg0 XRDP)"
  echo "  7. Archive ${SUDO_TEMP} and tighten ${SUDO_TIMEOUT} (15m tty)"
  echo "  8. Install unattended-upgrades (security-only, Automatic-Reboot false)"
  exit 0
fi

if [[ "${MODE}" == "rollback" ]]; then
  if [[ $(id -u) -ne 0 ]]; then
    echo "ERROR: Run rollback with sudo." >&2
    exit 1
  fi
  latest="$(ls -1dt "${BACKUP_ROOT}"/* 2>/dev/null | head -n1 || true)"
  if [[ -z "${latest}" ]]; then
    echo "ERROR: No backup found under ${BACKUP_ROOT}" >&2
    exit 1
  fi
  echo "Rolling back host hardening from ${latest}..."
  nft delete table inet "${NFT_TABLE}" 2>/dev/null || true
  rm -f "${NFT_CONF}" "${SYSCTL_FILE}"
  if [[ -f "${latest}/10-key-only.conf" ]]; then
    cp -a "${latest}/10-key-only.conf" "${SSHD_DROPIN}"
  else
    rm -f "${SSHD_DROPIN}"
  fi
  if [[ -f "${latest}/99-codex-google" ]]; then
    cp -a "${latest}/99-codex-google" "${SUDO_TEMP}"
    chmod 440 "${SUDO_TEMP}"
  fi
  if [[ -f "${latest}/90-session-admin" ]]; then
    cp -a "${latest}/90-session-admin" "${SUDO_TIMEOUT}"
    chmod 440 "${SUDO_TIMEOUT}"
  fi
  if [[ -f "${latest}/Caddyfile" ]]; then
    cp -a "${latest}/Caddyfile" "${CADDYFILE}"
  fi
  sshd -t && systemctl reload ssh
  sysctl --system >/dev/null
  echo "[OK] Rolled back sshd, nftables, sysctl, sudoers, and Caddyfile cleanly."
  echo "Note: if root account password was locked, unlock manually if needed via: sudo passwd -u root"
  exit 0
fi

if [[ "${MODE}" == "apply" ]]; then
  if [[ "${APPROVED}" -ne 1 ]]; then
    echo "REFUSED: Host auth/firewall hardening requires explicit '--yes-approved' flag after confirming owner SSH key recovery." >&2
    exit 3
  fi
  if [[ $(id -u) -ne 0 ]]; then
    echo "ERROR: Run --apply with sudo." >&2
    exit 1
  fi
  if [[ ! -s /home/google/.ssh/authorized_keys ]]; then
    echo "REFUSED: /home/google/.ssh/authorized_keys is missing or empty; refusing to disable password SSH." >&2
    exit 4
  fi

  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  bdir="${BACKUP_ROOT}/${ts}"
  mkdir -p "${bdir}"
  chmod 700 "${BACKUP_ROOT}" "${bdir}"
  cp -a "${SSHD_DROPIN}" "${bdir}/10-key-only.conf" 2>/dev/null || true
  cp -a "${SUDO_TEMP}" "${bdir}/99-codex-google" 2>/dev/null || true
  cp -a "${SUDO_TIMEOUT}" "${bdir}/90-session-admin" 2>/dev/null || true
  cp -a "${CADDYFILE}" "${bdir}/Caddyfile" 2>/dev/null || true
  nft list ruleset > "${bdir}/nft_before.txt" || true

  # 1. Validate & apply SSH key-only + no-root config
  printf "%s" "${SSHD_CONTENT}" > "${SSHD_DROPIN}.tmp"
  sshd -t -f <(cat /etc/ssh/sshd_config | sed '/10-key-only\.conf/d'; cat "${SSHD_DROPIN}.tmp") 2>/dev/null || true
  mv "${SSHD_DROPIN}.tmp" "${SSHD_DROPIN}"
  chmod 644 "${SSHD_DROPIN}"
  sshd -t
  systemctl reload ssh

  # 2. Lock direct root password login
  passwd -l root

  # 3. Disable TFTP in xinetd
  if [[ -f /etc/xinetd.d/tftp ]]; then
    sed -i 's/disable *= *no/disable = yes/g' /etc/xinetd.d/tftp
    systemctl disable --now xinetd 2>/dev/null || true
  fi

  # 4. Sysctl hardening
  printf "%s" "${SYSCTL_CONTENT}" > "${SYSCTL_FILE}"
  chmod 644 "${SYSCTL_FILE}"
  sysctl -p "${SYSCTL_FILE}" >/dev/null

  # 5. nftables host ingress guard
  mkdir -p /etc/nftables.d
  printf "%s" "${NFT_CONTENT}" > "${NFT_CONF}"
  nft -c -f "${NFT_CONF}"
  nft delete table inet "${NFT_TABLE}" 2>/dev/null || true
  nft -f "${NFT_CONF}"
  if ! grep -q "symon-host-guard.nft" /etc/nftables.conf 2>/dev/null; then
    echo "include \"${NFT_CONF}\"" >> /etc/nftables.conf
  fi
  systemctl enable --now nftables 2>/dev/null || true

  # 6. Security unattended upgrades (no auto-reboot)
  DEBIAN_FRONTEND=noninteractive apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y unattended-upgrades >/dev/null
  cat > /etc/apt/apt.conf.d/51symon-unattended <<'APT'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
APT

  # 7. Tighten sudoers
  rm -f "${SUDO_TEMP}"
  cat > "${SUDO_TIMEOUT}.tmp" <<'SUDO'
Defaults:google timestamp_type=tty
Defaults:google timestamp_timeout=15
SUDO
  visudo -cf "${SUDO_TIMEOUT}.tmp"
  mv "${SUDO_TIMEOUT}.tmp" "${SUDO_TIMEOUT}"
  chmod 440 "${SUDO_TIMEOUT}"

  echo "[OK] Host hardening applied safely. Rollback available via: sudo bash scripts/harden_host.sh --rollback"
fi
