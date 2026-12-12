# Symon Mining Systems — Licensing, Provenance & Supply-Chain Compliance

Applies `placement-triage` (`~/.agents/skills/placement-triage/SKILL.md`), `copyleft-trace` (`~/.agents/skills/copyleft-trace/SKILL.md`), and host security policies.

---

## 1. Strict Dual-Repository Licensing Boundary

| Component / Layer | License | Destination Repo (`placement-triage`) | Binary Linkage Audit (`copyleft-trace`) |
| :--- | :--- | :--- | :--- |
| **`symon-minerd-ctl` (`firmware/symon-mining-os/common/`)** | **SymonSaysLLC Proprietary License 1.0** | **`SymonSayDistribute`** (and `.worktrees/mining-systems`) | Pure ISO C11 + dynamic POSIX `libc` (`LGPL-2.1+` dynamic runtime exception) + `libgcc` GCC runtime exception. **Zero** GPL static or shared libs linked! |
| **`Symon Mining Control` (`engine/app/mining/`)** | **SymonSaysLLC Proprietary License 1.0** | **`SymonStack` / `SymonSayDistribute`** | Pure Python 3 stdlib + FastAPI (`MIT`) + Pydantic (`MIT`) over documented TCP/HTTP APIs (`:4028`, `:4433`, `:50051`). |
| **`Zynq` / `AM335x` Device Tree & `boot.cmd` Configs** | `GPL-2.0-only OR X11` (`symonML_v101.xdc` first-party constraints) | **`SymonSayOSS` / Dual** | DTS/boot configs compiled standalone via `dtc`/`mkimage` (build tools do not taint userland binaries). |
| **Linux Kernel + U-Boot + Yocto `meta-symon` / `Buildroot`** | **`GPL-2.0-only` / `GPL-3.0`** | **`SymonSayOSS` (`SymonSayOpen` for upstream tarballs)** | Strictly isolated in `SymonSayOSS` with full `LICENSE`, source pin SHA-256, and Complete Corresponding Source offer whenever firmware images distribute. |
| **Upstreams (`cgminer`, `bmminer`, `ESP-Miner/AxeOS`)** | **`GPL-3.0`** | **`SymonSayOSS` ONLY (NEVER statically linked into proprietary daemon)** | Communicate ONLY across process/socket boundary (`cgminer :4028` / Stratum IPC), never `dlopen`/static-link inside proprietary C code! |

---

## 2. Firmware Security & Hardware Safety Rules

1. **Zero Security-Bypass Exploits:** Never build, ship, or script signature-check circumvention, SSH drop-bear backdoors, or unauthorized NAND overwrites for locked post-2024 Bitmain `CV1835`/`Amlogic` or MicroBT `H616` miners.
2. **Physical Flashing Lock:** No automated script may ever flash or reboot a physical miner without explicit human authorization (`--flash` intentionally omitted from automated loops).
3. **Electrical & Thermal Hard Clamps:** `symon-minerd-ctl` enforces compile-time hard ceilings (`MAX_TEMP_C = 85.0`, `EMERGENCY_CUT_C = 95.0`, PSU brownout cut, watchdog heartbeat) overriding any external API tuning request.
4. **Reclaimed `/SymonCloud/KEEP/` Audit:**
   - `/SymonCloud/KEEP/apps_archive_src/symonML-miner/` -> `SymonSayDistribute` (first-party Vivado TCL, XDC pinouts, `.xsa`, ARM main.c).
   - `/SymonCloud/KEEP/symoneural-os-main/` -> Mixed `MIT` + `GPL-2.0`/`GPL-3.0` (`meta-symending`, `meta-symon`); isolate cleanly in `SymonSayOSS` for shipped OS images.
