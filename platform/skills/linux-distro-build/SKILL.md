---
name: linux-distro-build
description: >-
  Build and QEMU-verify Symon Linux Workstation, Lightweight Server, and Yocto/Embedded OS images in isolated containers.
license: SymonSaysLLC Proprietary License 1.0
---

# linux-distro-build

## Permissions Required
- **Classification:** Class B/D (strictly isolated build dir/Podman; NEVER touch prod host)

## Verified SymonStack References
- `docs/LINUX-DISTRIBUTION-ROADMAP.md`
- `platform/linux/`
- `/SymonCloud/KEEP/symoneural-os-main`

## Procedure
1. Check disk guard (`needed-gb 40+`) and build ONLY inside Podman/isolated chroot — never modify live `/` or reboot prod host.
2. Generate SPDX SBOM (`syft`), track kernel/firmware GPL compliance via `placement-triage`, and sign boot artifacts safely.
3. Boot-test resulting ISOs/images headless inside `qemu-system-x86_64` + OVMF before syncing verified images to `symoncloud:SymonDev/os/custom-linux-iso/`.

## Verification Step
```bash
qemu-system-x86_64 --version && podman --version
```
