---
name: symoncloud-storage
description: Enforce Symon Says LLC's 30 TB SymonCloud engineering storage policy across software builds, OS images, mining firmware, model exports, SDKs, and test reports while guarding local disk thresholds, production exclusions, and secret hygiene.
license: SymonSaysLLC Proprietary License 1.0
---

# SymonCloud 30 TB Engineering Storage

SymonCloud (`symoncloud:` via rclone, mounted at `/home/google/symoncloud`) is the **primary long-term storage platform** for all development artifacts (`symoncloud:SymonDev/`). Local Linux NVMe storage (`/home`, `/tmp`, `/SymonCloud`) is reserved for active runtimes, dependencies, temporary builds, compilation caches, and latency-sensitive workloads.

## Canonical Remote Taxonomy (`symoncloud:SymonDev/`)

- `apps/apple/<project>/<version>/` — Signed/verified `.ipa` & release manifests (no `.p8`, `.p12`, certs, or lockdown files)
- `apps/android/<project>/<version>/` — `.apk` / `.aab` artifacts (no keystores)
- `apps/desktop/<platform>/<project>/<version>/` — Windows/Linux packages & binaries
- `os/custom-linux-iso/<distro>/<version>/` — Custom Debian/Yocto ISOs & rootfs images
- `firmware/asic-mining/<target>/<version>/` — Antminer / Zynq XC7010 bitstreams, bootloaders & firmware builds
- `models/{datasets,checkpoints,exports}/<project>/<version>/` — Model research artifacts (production/SFT MinIO weights also mirror to `symoncloud:SymonStack-MinIO-Backups`)
- `repos/sdks-and-sources/<repo>/<version>/` — Clean repo bundles & SDK packages (no `.git`, `.venv`, `node_modules`, or `.env`)
- `reports/test-and-audit/<category>/` — Executive dashboards, benchmarks, QA reports & archives
- `_catalog/` — `catalog.json`, `CATALOG.md`, and `sha256-manifests/`

## Required Workflow for Every Build / Loop

1. **Pre-flight disk & cloud guard (must pass before heavy builds):**
   ```bash
   bash /home/google/SymonStack/scripts/symoncloud_storage.sh guard --needed-gb 5 --require-cloud
   ```
   Exit code `75` writes `/tmp/symoncloud-dev.paused` and requires pausing the development job safely.

2. **Build & test locally on NVMe/temp caches**, then push verified outputs:
   ```bash
   bash /home/google/SymonStack/scripts/symoncloud_storage.sh push \
     --category <category> --project <project> --version <version> \
     --src <local_artifact_or_dir> --notes "<summary>"
   ```

3. **Verify checksum & recoverability before reclaiming temporary local build caches:**
   ```bash
   bash /home/google/SymonStack/scripts/symoncloud_storage.sh verify <project>
   bash /home/google/SymonStack/scripts/symoncloud_storage.sh restore-test <remote_rel_path>
   ```

## Hard Safety Rules

- **Production Exclusion:** NEVER relocate, sync away, or alter live Symoneural production services (`symonstack.service`, `symon-links.service`, `minio.service`, `/etc/caddy`, `/MinIO`, `/SymonCloud/cache`, active auth/billing/WAL SQLite databases).
- **Zero Secrets / Customer Data:** Never upload `.env*`, API keys, `.p8`/`.pem`/`.key`/`.keystore`, SSH keys, Apple lockdown plists, Stripe/Twilio secrets, or customer databases. `symoncloud_storage.sh` blocks these automatically.
- **No Unverified Deletions:** Never delete unique source trees or local build outputs until `verify` passes (server-side SHA-256 equals local SHA-256) and recoverability is confirmed.
