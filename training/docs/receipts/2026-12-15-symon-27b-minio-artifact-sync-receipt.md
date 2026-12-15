# Symon 27B MinIO Artifact Tracking & Declared Sync Receipt — 2026-12-15

## 1. Scope and Durability Honesty (Artifact Tracking — NOT an Off-Site Backup)

This upload establishes **tracked artifact parity** in local MinIO (`local/symon-model-training`) so that `/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf` (`14.27 GiB`) and `training/symon-27b/exports/symon_27b.imatrix` (`22.26 MiB`) are no longer stranded solely inside a cache directory or outside `sync_artifacts.sh` scope.

**Host & Filesystem Identity (read live via `whereami.py` & `mc admin info local` on 2026-12-15):**
- **Host:** `symon` (`machine-id: 16528b8b01044c3197f5b38bdc3e6a95`, kernel `7.1.13+deb14-amd64`)
- **Source Artifacts (`Symon-27B-IQ4_XS.gguf`, `symon_27b.imatrix`):**
  - Mount: `/home` -> `/dev/nvme0n1p3` (`ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`, internal NVMe `CT2000P310SSD8`, `249G` free)
- **Live MinIO Backing Store (`minio.service` `PID 1976`, `drives=['/MinIO/minio-data']`):**
  - Mount: `/MinIO` -> `/dev/sda1` (`ext4`, UUID `08966869-419c-4eae-8075-a4d3a3b55b75`, attached USB enclosure, `595G` free before upload)
- **Durability Warning (Explicit):**
  - Although live MinIO has since moved off `/dev/nvme0n1p3` (`/home/google/SymonStack/engine/storage/minio-data`) onto attached USB partition `/dev/sda1` (`/MinIO/minio-data`), **both devices sit physically on the same workstation**.
  - Treat this upload strictly as **local artifact tracking and cache-loss protection**, **NOT** an independent off-site disaster backup. Off-site durability still requires syncing to `symoncloud:` (rclone remote) or external S3.

---

## 2. Root Cause Closed (`verify` and `push` Unified on `list_declared_artifacts()`)

Previously, `training/sync_artifacts.sh` scanned only `REPO_ROOT` (`/home/google/SymonStack/training/`) for `*.pt`, `*.bin`, `*.safetensors`, and `*.gguf`:
1. `Symon-27B-IQ4_XS.gguf` lived outside `REPO_ROOT` at `/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf` (`in_scan_root=no`).
2. `training/symon-27b/exports/symon_27b.imatrix` had extension `.imatrix`, which was excluded from the `find` filter.
3. As a result, `bash training/sync_artifacts.sh verify` exited `0` (`20/20 matched`) while both production Symon 27B artifacts were absent from MinIO.

**Fix implemented (`7489a89` + follow-up commit):**
- `list_declared_artifacts()` in `training/sync_artifacts.sh` is now the single shared definition consumed by **both** `cmd_verify` and `cmd_push`.
- It resolves declared active/production artifacts from `training/registry.json` (`status` in `active_local`/`active`/`production` -> `commissioning_report.json` `gguf_path` + `gguf_size_bytes`, plus `required_artifacts` including `training/symon-27b/exports/symon_27b.imatrix`, plus optional `DECLARED_ARTIFACTS_FILE`).
- Both `verify` and `push` fail closed on missing local declared files, expected-size mismatches, malformed registries, or missing/corrupt remote objects.

---

## 3. Verified Upload & Full S3 Read-Back SHA-256 Parity

Uploaded via `bash training/sync_artifacts.sh push` (using `mc cp --checksum SHA256`), followed by `bash training/sync_artifacts.sh verify` and full `mc cat | sha256sum` read-back:

| Bucket Key (`local/symon-model-training/...`) | Local Source Path | Size (Bytes) | Local & Full S3 Read-Back SHA-256 | MinIO ETag / Composite Checksum | Result |
| :--- | :--- | ---: | :--- | :--- | :---: |
| `symon-27b/exports/Symon-27B-IQ4_XS.gguf` | `/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf` | `15,318,431,360` | `7e3bc301a7154d9d1d924ed0b756178cf32a59febd7ef4fd3e8c91191afc052b` | `f045cbf32c033f8caddfdbdf2ca6bad0-914` / `CsOGBHjyBkxB3GT/+kk0FQIy5No3xtxyzSQ1gqxxk5Q=-914` | `MATCH` |
| `symon-27b/exports/symon_27b.imatrix` | `/home/google/SymonStack/training/symon-27b/exports/symon_27b.imatrix` | `23,337,152` | `bb0c7cb41dee07f152f4190dd2b96b9b2e6895a7b652f6e55657a726294ae7e0` | `7155a54e454646cd44a1e76d9b5c424f-2` / `uw6YqwZa9moo8LyXsN7kweK+jDa4AFFfpkjO9bLIjpw=-2` | `MATCH` |

- **Post-upload bucket summary (`mc ls --recursive --summarize local/symon-model-training`):** `80` objects, `82 GiB` total (up from `78` objects, `68 GiB`).
- **Post-upload `bash training/sync_artifacts.sh verify`:** `Verified: 20/20 matched (0.60 GiB total), 0 failed.` + `Declared: 2/2 matched, 0 failed, 0 declaration error(s).` (`exit 0`).
- **Automated tests (`tests/test_sync_artifacts_content_verify.py`):** `14/14` passed (`T1`–`T14`).
