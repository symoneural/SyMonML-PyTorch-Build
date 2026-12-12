# Symon Linux Distribution Engineering Roadmap

Establishes an isolated, maintainable three-path Linux distribution engineering capability without modifying, breaking, or rebooting our hardened production Debian 13 host.

---

## 1. Independent Path Evaluation: Debian `live-build` vs `Yocto/OE` vs `Buildroot`

| Criteria | Path A: Workstation Desktop & AI (`Debian live-build`) | Path B: Slim Inference Server (`Debian debootstrap / live-build`) | Path C: Embedded & Appliance (`Yocto Scarthgap` + `Buildroot` eval) |
| :--- | :--- | :--- | :--- |
| **Target Hardware** | NVIDIA RTX / x86_64 workstations | Rack/workstation GPU headless nodes | Dedicated AI/miner/edge appliances & Zynq XC7010 BSP (`symoneural-os-main`) |
| **Upstream Base** | Debian 13 (Trixie) + KDE Plasma (`Kde-plasma-deb13-setup-script`) + SymonStack `.deb` | Minimal Debian 13 Trixie + systemd + Caddy + CUDA + Podman | Yocto 5.0 LTS `Scarthgap` (`meta-symon`, `meta-symoneural` in `/SymonCloud/KEEP/`) or Buildroot 2025.02+ for ultra-tiny initramfs |
| **NVIDIA CUDA Integration** | Native signed Debian/NVIDIA `.deb` repos (`cuda-13.4`, `615.x` drivers, DKMS + MOK) | Native `.deb` runtime packages + headless persistence daemon | Yocto custom BSP / vendor kernel headers (painful for proprietary NVIDIA Desktop drivers -> use Debian for Path A/B!) |
| **Build Time & Scratch** | `[Estimate]` ~10–25 min, ~15–25 GB temp ISO cache | `[Estimate]` ~5–12 min, ~8–15 GB cache | `[Estimate]` ~1–4 hrs cold BitBake + 50–150 GB sstate (`symoncloud:symon-sstate-backup.tar.gz`) |
| **Recommendation** | **Primary Choice** for AI Desktop Workstation | **Primary Choice** for Inference Server & ISO Installer | **Primary Choice** ONLY for custom embedded/FPGA/arm/appliance images (Buildroot preferred for tiny recovery/ASIC initramfs) |

---

## 2. Architecture & Reuse Assets (`platform/linux/`)

Reuses proven artifacts already inspected on this machine:
- `/SymonCloud/KEEP/symoneural-os-main/Kde-plasma-deb13-setup-script/` -> Desktop workstation baseline
- `/SymonCloud/KEEP/symoneural-os-main/meta-symoneural/` & `meta-symon/` -> Yocto Scarthgap layers
- `/SymonCloud/KEEP/apps_archive_src/symonML-miner/` -> XC7010 hardware `.xsa` / scripts (missing `/tools/Xilinx/Vivado/2023.2` on current host; logged cleanly)
- Starter isolated package manifests & layer stubs committed in [`platform/linux/`](../platform/linux/):
  - `workstation-packages.list`
  - `server-packages.list`
  - `meta-symoneural-layer.conf`

---

## 3. Build, Security, Licensing & Recovery Standards

1. **Strict Host Isolation:** Run `live-build`, `debootstrap`, and `bitbake` strictly inside **isolated Podman build containers** or temp workspaces mounted under `/home/google/SymonBuilds/linux-iso/`, gated first by `bash scripts/symoncloud_storage.sh guard --needed-gb 40`. NEVER invoke `dpkg`/`apt`/chroot tooling directly against host `/`!
2. **CUDA, Kernel & Secure Boot Signing:**
   - Pin NVIDIA driver & CUDA packages in Debian APT preferences; sign out-of-tree DKMS kernel modules and EFI UKI/Shim kernels cleanly using offline MOK/`sbsign` keys (`sbsigntool 0.9.4` + `mokutil 0.7.2` already verified on host — keep signing private keys offline!).
3. **Firewall, SSH & Hardening Defaults:** Match hardened Debian host baselines ([HOST-SECURITY-AUDIT-2026-12-12.md](HOST-SECURITY-AUDIT-2026-12-12.md)): key-only SSH, `PermitRootLogin no`, UFW deny-by-default inbound, Caddy TLS for public routes, WireGuard private admin plane, Podman rootless runtime.
4. **Native SymonStack Integration:** Install SymonStack web/API/CLI via versioned signed `.deb` packages + hardened systemd user/system units (`UMask=0077`, `NoNewPrivileges=yes`) rather than manual `git clone` steps.
5. **Installer, Live ISO, Updates & Rollback:**
   - Generate compressed SquashFS + hybrid UEFI/BIOS ISOs using `mksquashfs` + `xorriso` (both installed on host).
   - Serve signed internal APT repository (`dpkg-scanpackages` + offline GPG Release sig) with A/B root snapshot / Btrfs or pre-upgrade backup tarballs for atomic rollback.
6. **Software Licensing & SBOM Generation:**
   - Kernel, systemd, GNU userland, and Yocto GPL recipes carry `GPL-2.0`/`GPL-3.0` obligations upon binary ISO distribution: keep corresponding source tarballs/manifests pinned and mirrored in `SymonSayOpen` / `SymonCloud`, keep proprietary SymonStack apps clearly separated in user-space `.deb` packages, and generate full SPDX/CycloneDX SBOMs (`syft`) per ISO release.
7. **QEMU Verification Gate (Mandatory Before Cloud Sync):**
   - Test every generated ISO/disk image inside headless `qemu-system-x86_64` (`QEMU 10.0.13` + OVMF + KVM) verifying boot to systemd target, network up, SSH hardening, and package integrity, then push verified ISOs + SHA-256 + SBOMs to `symoncloud:SymonDev/os/custom-linux-iso/`.
