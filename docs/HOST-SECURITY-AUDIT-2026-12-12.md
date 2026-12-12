# Debian Production Host Security Assessment (`symon`)

**Assessment Date:** `2026-12-12`  
**Host OS & Kernel:** Debian GNU/Linux `7.1.13+deb14-amd64` (`x86_64`)  
**GPU / Compute:** NVIDIA GeForce RTX 5070 Ti (`Driver 615.71.10`, `CUDA 13.4`, Persistence Mode Enabled, SecureBoot Enabled)  
**Scope:** Full-host assessment across auth/SSH/sudoers, firewall/ports, WireGuard/Caddy/TLS, systemd isolation, credentials/DB permissions, kernel/SecureBoot/NVIDIA updates, Fail2Ban logging, backups/DR, and container/Python runtime security.

---

## 1. Security Actions Already Applied Safely (Zero Disruption)

1. **Secrets, Runtime Config & Database Filesystem Hardening:**
   - Tightened `/home/google/.config/symon/` and `/home/google/SymonStack/engine/api/data/` from `0775` to **`0700`**.
   - Tightened all runtime SQLite databases (`symon_auth.sqlite3`, `symon_billing.sqlite3`, `symon_feedback.sqlite3`, `symon_dots.sqlite3`, `symon_memory.sqlite3`, `symon_ide_jobs.sqlite3`), `symon-ide.conf`, and server config JSONs (`symon_hardware.json`, `symon_identity.json`, `symon_skills.json`, `local_transport.json`) to **`0600`** (`symonstack.service` runs under `google`, closing read access to all other local UIDs such as `caddy`, `xrdp`, and `_apt`).
2. **Application Layer Security & Billing Parity (Deployed & Live on `main` `e44e7e9`):**
   - Added brute-force rate limiting (`429 Retry-After`) on `/api/auth/login` and `/api/auth/register`.
   - Closed unauthenticated & unmetered access on `POST /api/sigils/*`, `/api/voice/*`, `/api/live/*`.
   - Added HTTP response headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` on `/api/auth/*` & `/api/billing/*`, and `frame-ancestors 'none'; base-uri 'self'` CSP).
3. **Off-NVMe SQLite WAL Disaster Recovery Automation:**
   - Added [symon_host_backup.sh](file:///home/google/SymonStack/scripts/symon_host_backup.sh) mirroring consistent hot SQLite snapshots (`sqlite3.Connection.backup()` + SHA-256 verification) from `nvme0n1` (`engine/api/data/backups/`) onto separate physical storage `/dev/sda1` (`/MinIO/symon-db-backups/`) with `0700`/`0600` modes via user systemd timer `symon-backup.timer` (plus `UMask=0077` hardening template).

---

## 2. Host Findings Requiring Explicit Approval Before Applying

*(Preserved untouched per operational guardrail — changing firewall rules, SSH auth, sudoers, routing, or system services without verification & approval could interrupt remote access or companion traffic.)*

| Domain | Observed Risk / Finding | Recommended Fix (Staged in `scripts/harden_host.sh`) | Impact / Prerequisite |
| :--- | :--- | :--- | :--- |
| **Root & SSH Auth** | `root` has active password auth (`P` in `/etc/shadow`, `/root/.ssh/` empty); `/etc/ssh/sshd_config.d/10-key-only.conf` sets `PasswordAuthentication yes`, `KbdInteractiveAuthentication yes`, `PermitRootLogin prohibit-password`, and `X11Forwarding yes` on public `:22222`. | Set `PermitRootLogin no`, `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PubkeyAuthentication yes`, `AllowUsers google`, `MaxAuthTries 3`, `X11Forwarding no`; validate `sshd -t`; lock root password (`passwd -l root`). | Verify your external/iPhone SSH key login to `google` on port `22222` AND confirm local console login for `google` first. |
| **Host Firewall** | `ufw` is `inactive` and `nft list ruleset` defaults `input` to `accept` with no drop rule. `xrdp` (`*:28673`), `cupsd` (`*:631`), `avahi` (`5353`), and Gradle LSP UDP ports listen on all interfaces. | Enable explicit `nftables` ingress policy (`policy drop` with allow-before-drop: `lo`, `established/related`, `icmp/icmpv6`, `80/tcp`, `443/tcp+udp`, `22222/tcp` ratelimited, and `:28673` accepted **only** from `iifname "wg0"` / LAN if desired). Preserves `wg0` (`table 51820`) and `10151`/`10152` `enp4s0` policy routes untouched. | Verify remote access & optional LAN targets (`enp4s0` printer / Android TV ADB) before enabling default-drop firewall. |
| **Sudoers Escalation** | `/etc/sudoers.d/99-codex-google` grants `(ALL:ALL) NOPASSWD: ALL`; `90-session-admin` sets 12-hour global `timestamp_timeout=720`; `google-claude` permits unrestricted `NOPASSWD` `cp/mv/install/tee` as root. | Archive & remove `99-codex-google` and unrestricted file-write entries once automation finishes; tighten `timestamp_timeout=15`, `timestamp_type=tty`. | Future root administrative commands prompt `google` for password interactively. |
| **Legacy `xinetd` / `tftp` & Unused Daemons** | `/etc/xinetd.d/tftp` has `disable = no`; `cupsd` binds `0.0.0.0:631`; `avahi-daemon` & `ModemManager` are active. | Set `disable = yes` on `tftp` / stop `xinetd` unless network-booting appliances; bind `cupsd` to `127.0.0.1` (`Listen localhost:631`); disable unused `ModemManager` (`bluetooth` left untouched if desktop uses BT). | Confirm no TFTP appliance or LAN shared printer depends on host broadcast. |
| **Caddy Edge HSTS & Webhook Scope** | `/etc/caddy/Caddyfile` serves TLS cleanly (`symoneural.com`) but omits `Strict-Transport-Security` header. | Add `header Strict-Transport-Security "max-age=31536000; includeSubDomains"` cleanly (keep `/api/billing/webhook -> 127.0.0.1:9100`); validate with `caddy validate`. | Ensures strict browser HSTS without affecting Stripe webhook POSTs or loopback calls. |
| **Updates & Kernel Sysctl** | `unattended-upgrades` package is missing (`apt-get -s upgrade` currently `0` pending); `kernel.kptr_restrict = 0`; `net.ipv4.conf.all.rp_filter = 0`. | Install & configure security-only `unattended-upgrades` (auto-reboot disabled so GPU training/serving is never interrupted unexpectedly); set `kernel.kptr_restrict=2`, `net.ipv4.conf.all.rp_filter=2` (**loose** mode required for `enp4s0`/`wg0` asymmetric routing — never `1`!), `fs.suid_dumpable=0`. | No automatic reboot; preserves WireGuard policy routing and GPU compute mode. |
| **Systemd Service Hardening** | `symonstack.service` exposure score `9.8 UNSAFE` (`UMask` default `0022`, no `NoNewPrivileges=yes`). | Install `systemd/symonstack.service.d/hardening.conf.template` (`UMask=0077`, `NoNewPrivileges=yes`, `ProtectKernelTunables=yes`, `RestrictSUIDSGID=yes`) and restart cleanly outside active training runs. | Verified compatible with `symon-stdio` + Python Open MCP child processes; keeps GPU CUDA unrestricted. |

---

## 3. Verified Healthy Host Controls

- **Secure Boot & Signed Kernel Modules:** UEFI `SecureBoot enabled`; Debian `7.1.13+deb14-amd64`; NVIDIA `615.71.10` DKMS built cleanly with Persistence Mode active (`RTX 5070 Ti`).
- **Fail2Ban Intrusion Prevention:** Running actively on `nftables` protecting `sshd` (`:22222`) and `xrdp` (`:28673`, `maxretry=4`, `findtime=10m`, `bantime=1h`).
- **Kernel Mitigations Already Active:** `net.ipv4.tcp_syncookies = 1`, `kernel.dmesg_restrict = 1`, `fs.protected_symlinks = 1`, `fs.protected_hardlinks = 1`, `kernel.unprivileged_bpf_disabled = 2`.
- **Internal Service Isolation:** MinIO (`127.0.0.1:9000/:9001`), Portal (`127.0.0.1:8000`), Engine API (`symon-api.sock` mode `0600`), Links (`127.0.0.1:65080`), and `stdio` C++/MCP servers bind strictly to loopback/UDS/pipes (unreachable from WAN).

---

## 4. Safe Apply & Instant Rollback Workflow

Preview every staged configuration without writing anything:
```bash
sudo bash scripts/harden_host.sh --dry-run
```
Apply **only after verifying SSH key login for `google` and approving all changes above**:
```bash
sudo bash scripts/harden_host.sh --apply --yes-approved
```
Immediate rollback to pre-hardening backups:
```bash
sudo bash scripts/harden_host.sh --rollback
```
