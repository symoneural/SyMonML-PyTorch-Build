# Symon Mining OS — Embedded Architecture & BSP Design

## 1. Build System Evaluation (`Yocto` vs. `Buildroot` vs. `OpenWrt`)

| Criteria | Yocto Scarthgap (`meta-symon-mining` + `meta-symending`) | Buildroot (`2025.02+` LTS) | OpenWrt / Braiins-style Fork | Selected Role |
| :--- | :--- | :--- | :--- | :--- |
| **Footprint & Rebuild Speed** | 50–150 GB sstate; slower cold build | 10–25 min builds, tiny `8–32 MB` SquashFS+uImage | Fast opkg feeds; ~16 MB NOR/NAND friendly | **Buildroot / OpenWrt-minimal for Tier 1 NAND miners (`Zynq`/`BBB`); Yocto Scarthgap + Mender (`meta-symending`) for SD/eMMC A/B OTA appliances.** |
| **A/B Atomic Rollback** | Native via reused `meta-symending` (`meta-mender-core`) | Custom dual-partition U-Boot script | `sysupgrade` / dual bank | **Yocto + Mender A/B** OR dual-slot `boot.cmd` (`boot_slot` / `bootcount` rollback). |
| **Reuse of Existing Symon IP** | Directly reuses `/SymonCloud/KEEP/symoneural-os-main/` + `symonML_hw.xsa` | Clean CMake/Makefile package for `symon-minerd-ctl` | Clean `.ipk` package skeleton | Both cleanly build identical **`symon-minerd-ctl`** binary! |

---

## 2. Partition Layout & A/B Failsafe Boot Flow (`Zynq XC7010` / `BBB`)

```text
BootROM ──▶ SPL / FSBL (BOOT.bin) ──▶ U-Boot + boot.scr (checks bootcount <= 3; auto-falls back Slot A <-> Slot B)
                                        │
          ┌─────────────────────────────┴─────────────────────────────┐
          ▼                                                           ▼
   [Slot A Kernel+DTB + SquashFS RO]                           [Slot B Recovery/Prev RootFS]
          │                                                           │
          └──────────────▶ Linux (systemd/init) + Hardware Watchdog ──┘
                                 │
                    symon-minerd-ctl (Proprietary)
                     ├─ Safe Fan PID + Thermal Cut (<=85C / 95C cut)
                     ├─ PSU Voltage / PGOOD Monitor
                     ├─ V/f Autotuner (Stock-Bounded Profile)
                     └─ REST/JSON Telemetry + Auditable DevFee (Default OFF)
```

---

## 3. Verification Staging Separation (Honest Quality Gates)

Every firmware artifact carries an explicit strict `validation_stage` flag:
1. **`source_candidate`** — Reviewed C/DTS/Yocto source in `.worktrees/mining-systems`.
2. **`cross_compiled_host_tested`** — Compiled cleanly via `arm-linux-gnueabihf-gcc`, `aarch64-linux-gnu-gcc`, `dtc`, `mkimage` + deterministic unit tests passing.
3. **`emulator_verified`** — Booted inside headless `qemu-system-x86_64` minimal Linux VM (`initramfs` + `/boot/vmlinuz`) verifying thermal cutoff, A/B slot rollback, and JSON output live.
4. **`physical_hardware_verified`** — Reserved **exclusively** for real silicon bench verification (NEVER claimed without physical test logs!).
