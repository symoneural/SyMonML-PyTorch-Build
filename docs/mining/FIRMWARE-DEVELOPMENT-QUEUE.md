# Symon Mining Systems — Firmware R&D Development Queue

- **Last Cycle Updated:** `2026-12-13T13:41:14Z`
- **Last Run ID:** `32` · **Cloud Archive:** `verified`

| Priority | Target Hardware / Deliverable | Current Validation Stage | Next Automated Milestone | Hardware / Blocker Notes |
| :---: | :--- | :--- | :--- | :--- |
| **P0** | **`symon-minerd-ctl` C11 Safety & Control Engine** (`x86_64`, `ARMv7`, `ARM64`, QEMU Linux Init) | `cross_compiled_and_qemu_verified` | Maintain unit & QEMU assertions across every 30-min cycle | Passes native `test_minerd_ctl` (4/4) & headless QEMU 6.12 Linux VM boot (`exit_code=0`); pending physical board bench |
| **P1** | **Target #1: Antminer T17 / S19 / S19j (`Zynq XC7010` / `XC7007` SD-Boot BSP)** | `host_compiled_uimage_fit_pending_hardware` | Generate full Yocto `wic` / SD card bundle inside container build | `zynq-symon-xc7010-antminer.dtb`, `boot.scr`, `symon-mining-xc7010.itb` verified via `dtc`/`mkimage`; Vivado absent (reusing `symonML_hw.xsa`); requires physical S19/T17 UART bench |
| **P2** | **Target #2: Antminer S19k Pro (`AM335x BBB`) + Stock Fleet `Symon Mining Control`** | `backend_ui_and_dtb_staged` | Add real LAN test miners & expand `Whatsminer v3` metrics in Portal | `am335x-symon-s19k-bbb.dtb`, OpenWrt `Makefile`, `/api/admin/mining/*`, & Portal UI active; post-2024 `CV1835`/`Amlogic` signed boards restricted to API mode |
| **P3** | **Target #3: MicroBT Whatsminer M60S / M50S (`H616 CB6-V10`) + Bitaxe Gamma 601** | `dtb_and_api_clients_staged` | Validate live Port 4433 v3 / AxeOS HTTP hardware when connected to LAN | Signed H616 blocks custom firmware flash cleanly respected; `esp-idf` absent locally |
| **P4** | **ARM System QEMU Emulation (`qemu-system-arm`)** | `blocked_missing_pkg` | Defer until operator approves installing `qemu-system-arm` | Host OS hardened; do not mutate APT packages unprompted |
