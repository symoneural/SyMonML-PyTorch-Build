# `firmware/symon-os/` — Symon OS Three-Role Yocto Layer Stack

Textbook **Yocto Project Reference Manual** layering for Symon Says LLC — strictly separating hardware BSP, distribution policy, and Symon software across three clean machine roles mapped directly to `/`:

| Role | Yocto Image | Machine | Purpose & `/` Boundary |
| :--- | :--- | :--- | :--- |
| **`Symon_ThinClient`** | `symon-image-thinclient` | `symon-x86-64` | 100% stateless UI + TLS edge (`/usr/share/symon/web`, `/usr/libexec/symon-thinclient`, `/etc/symon/Caddyfile.thinclient`). Zero GPU, zero CUDA, zero customer DBs. |
| **`Symon_Server`** | `symon-image-server` | `symon-rtx5070ti` (or `symon-x86-64`) | Stateful API, accounts, Stripe billing, storage (`/usr/libexec/symon-server`, persistent `/var/lib/symon/{db,storage}`). Colocates `Symon_Engine` when `SYMON_COLOCATE_ENGINE="1"` (default today); flip to `"0"` when splitting engine onto a rack. |
| **`Symon_Engine`** | `symon-image-engine` | `symon-rtx5070ti` | GPU compute (LLM) + image rendering behind `virtual/symon-engine` (`symon-engine-llamacpp` today, `symon-engine-cuda` as you build it) + minimal CUDA 13.4.3 runtime (`libcudart`, `libcublas`, `libcublasLt`). Weights live on `/var/lib/symon/models`, never inside the OS rootfs. |

## Layer Layout (Upstream OE-Core / Poky Never Edited)

1. **`meta-symon-bsp/`** — Machine configs (`symon-x86-64`, `symon-rtx5070ti`), minimal NVIDIA CUDA `13.4.3` redistributables (`cuda_cudart` + `libcublas` with verified `redistrib_13.4.3.json` SHA-256s), and NVIDIA `615.71.10` driver recipe.
2. **`meta-symon-distro/`** — `symon.conf` (`DISTRO="symon"`, `systemd`, `virtual/symon-engine`, eSDK defaults) + `conf/templates/symon-os/`.
3. **`meta-symon/`** — Only Symon recipes, packagegroups, and images (`symon-thinclient`, `symon-server`, `symon-engine-{llamacpp,cuda}`).

## Two-Lane Workflow (Factory + Extensible SDK)

```bash
# Lane 1 — Factory (occasionally): build images and stamp out the frozen eSDK
export SYMON_OS_ROOT=/home/google/SymonStack/firmware/symon-os
export BB_ENV_PASSTHROUGH_ADDITIONS="${BB_ENV_PASSTHROUGH_ADDITIONS:-} SYMON_OS_ROOT"
TEMPLATECONF="${SYMON_OS_ROOT}/meta-symon-distro/conf/templates/symon-os" \
    source /path/to/openembedded-core/oe-init-build-env build-symon

MACHINE=symon-x86-64    bitbake symon-image-thinclient
MACHINE=symon-rtx5070ti bitbake symon-image-server
MACHINE=symon-rtx5070ti bitbake -c populate_sdk_ext symon-image-server

# Lane 2 — Daily dev inside the installed eSDK (fast frozen sstate cache)
devtool modify symon-engine-cuda
devtool build symon-engine-cuda
devtool deploy-target symon-engine-cuda root@<target-ip>
devtool finish symon-engine-cuda "${SYMON_OS_ROOT}/meta-symon"
```
