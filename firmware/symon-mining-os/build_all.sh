#!/usr/bin/env bash
# Reproducible cross-compilation, DTB/FIT packaging, C unit test, and headless QEMU Linux VM boot check
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${SYMON_MINING_OUT_DIR:-${ROOT}/out}"
mkdir -p "${OUT_DIR}"

echo "=== 1. Compiling & Running Native C Safety/Control Unit Tests ==="
gcc -O2 -Wall -Wextra -Werror -DSYMON_MINERD_LIB_ONLY -I"${ROOT}/common/include" \
  "${ROOT}/common/src/symon_minerd_ctl.c" "${ROOT}/common/tests/test_minerd_ctl.c" \
  -lm -o "${OUT_DIR}/test_minerd_ctl"
"${OUT_DIR}/test_minerd_ctl"

echo "=== 2. Building Native x86_64 + Cross-Compiling ARMv7 (Zynq/BBB) & ARM64 (H616) Binaries ==="
gcc -O2 -Wall -Wextra -Werror -I"${ROOT}/common/include" \
  "${ROOT}/common/src/symon_minerd_ctl.c" -lm -o "${OUT_DIR}/symon-minerd-ctl-x86_64"
arm-linux-gnueabihf-gcc -O2 -Wall -Wextra -Werror -I"${ROOT}/common/include" \
  "${ROOT}/common/src/symon_minerd_ctl.c" -lm -o "${OUT_DIR}/symon-minerd-ctl-armv7"
aarch64-linux-gnu-gcc -O2 -Wall -Wextra -Werror -I"${ROOT}/common/include" \
  "${ROOT}/common/src/symon_minerd_ctl.c" -lm -o "${OUT_DIR}/symon-minerd-ctl-aarch64"

echo "=== 3. Compiling Device Trees (.dtb) & U-Boot Boot/FIT Images ==="
dtc -@ -I dts -O dtb -o "${OUT_DIR}/zynq-symon-xc7010-antminer.dtb" \
  "${ROOT}/bsp/zynq-xc7010-antminer/zynq-symon-xc7010-antminer.dts"
dtc -I dts -O dtb -o "${OUT_DIR}/am335x-symon-s19k-bbb.dtb" \
  "${ROOT}/bsp/am335x-bbb-antminer/am335x-symon-s19k-bbb.dts"
dtc -I dts -O dtb -o "${OUT_DIR}/sun50i-h616-whatsminer-cb6.dtb" \
  "${ROOT}/bsp/allwinner-h616-whatsminer/sun50i-h616-whatsminer-cb6.dts"

mkimage -A arm -O linux -T script -C none -n "Symon A/B Boot" \
  -d "${ROOT}/bsp/zynq-xc7010-antminer/boot.cmd" "${OUT_DIR}/boot.scr"
cp -f "${ROOT}/bsp/zynq-xc7010-antminer/symon-mining-zynq.its" "${OUT_DIR}/symon-mining-zynq.its"
(cd "${OUT_DIR}" && mkimage -f "symon-mining-zynq.its" "symon-mining-xc7010.itb")

echo "=== 4. Building Static QEMU Initramfs & Booting Headless Linux Kernel ==="
if gcc -static -O2 -Wall -Wextra -Werror "${ROOT}/qemu/qemu_init.c" -o "${OUT_DIR}/qemu_init" 2>/dev/null && \
   gcc -static -O2 -Wall -Wextra -Werror -I"${ROOT}/common/include" "${ROOT}/common/src/symon_minerd_ctl.c" -lm -o "${OUT_DIR}/symon-minerd-ctl-static" 2>/dev/null; then
  INIT_WORK="$(mktemp -d)"
  cp "${OUT_DIR}/qemu_init" "${INIT_WORK}/init"
  cp "${OUT_DIR}/symon-minerd-ctl-static" "${INIT_WORK}/symon-minerd-ctl"
  chmod +x "${INIT_WORK}/init" "${INIT_WORK}/symon-minerd-ctl"
  (cd "${INIT_WORK}" && printf "init\nsymon-minerd-ctl\n" | cpio -o -H newc --quiet | gzip -9 > "${OUT_DIR}/symon-mining-initrd.cpio.gz")
  rm -rf "${INIT_WORK}"

  KERNEL="$(ls /boot/vmlinuz-6.12* /boot/vmlinuz-* 2>/dev/null | head -n 1 || true)"
  if [[ -n "${KERNEL}" && -r "${KERNEL}" ]]; then
    echo "Booting QEMU headless VM using ${KERNEL}..."
    QEMU_ACCEL=(-M pc -cpu max)
    if [[ -r /dev/kvm && -w /dev/kvm ]]; then
      QEMU_ACCEL=(-M pc -cpu host -enable-kvm)
    fi
    rm -f "${OUT_DIR}/qemu_boot.log"
    timeout 25 qemu-system-x86_64 "${QEMU_ACCEL[@]}" -m 512M -display none -monitor none \
      -serial "file:${OUT_DIR}/qemu_boot.log" -no-reboot \
      -kernel "${KERNEL}" -initrd "${OUT_DIR}/symon-mining-initrd.cpio.gz" \
      -append "console=ttyS0,115200n8 quiet rdinit=/init panic=-1" || true
    tail -n 20 "${OUT_DIR}/qemu_boot.log"
    grep -q "SYMON-QEMU-VERIFIED: exit_code=0" "${OUT_DIR}/qemu_boot.log"
    echo "QEMU BOOT VERIFIED OK"
  else
    echo "WARN: readable /boot/vmlinuz missing; skipped QEMU VM boot"
  fi
else
  echo "WARN: static libc unavailable; skipping QEMU static initramfs"
fi

echo "=== 5. Emitting SHA-256 Checksums ==="
(cd "${OUT_DIR}" && sha256sum symon-minerd-ctl-* *.dtb boot.scr symon-mining-xc7010.itb > SHA256SUMS.txt)
ls -lh "${OUT_DIR}"
