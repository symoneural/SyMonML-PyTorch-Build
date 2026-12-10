# engine/storage — Self-Hosted MinIO S3 Object Storage (Port 9000 / Console 9001)

- **Role:** Headless S3 object storage server (runs natively via `systemd --user minio.service`)
- **Operations Runbook:** [PROJECT-MAP.md — Runbook F](../../PROJECT-MAP.md#8-runbook-f-minio-s3-artifact-sync)
- **Relocation & S3 Receipts:** [2026-12-09-minio-storage-relocation.md](../../training/docs/receipts/2026-12-09-minio-storage-relocation.md)
- **S3 API:** `http://127.0.0.1:9000` (loopback-only; Admin WebUI views read-only inventory at `/administration/minio/`)
- **Web Console:** `http://127.0.0.1:9001` (loopback-only root console using `~/.config/minio/env`)
- **Active Backing Store (real directory, gitignored via `/engine/storage/minio-data/`):** `/home/google/SymonStack/engine/storage/minio-data` (`/dev/nvme0n1p3`, `ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`)
- **Credentials:** `/home/google/.config/minio/env` (`chmod 600`, host-only, outside Git)
- **Bucket / Alias:** `local/symon-model-training` (`mc` alias `local` → `http://127.0.0.1:9000`)
- **Off-Disk Cloud Mirror:** `symoncloud:SymonStack-MinIO-Backups` via `rclone` (`make sync-cloud-dryrun` / `make sync-cloud`)
- **License boundary:** Runs strictly as an external process over HTTP S3 API — zero code linkage into `engine/api`, `bridges/`, or `portal/`.

## Plain-English MinIO / S3 Guide

Think of S3/MinIO like an industrial SCADA historian + file vault separated from your Git source tree:
- **Git tracks small text code/configs.** Large multi-GB model weights (`*.pt`, `*.safetensors`, `*.gguf`, `*.bin`) stay out of Git and live in **MinIO Bucket `symon-model-training`**.
- **Object Key = Relative Path.** E.g., local file `training/symon-322m-instruct/deploy/exports/gguf/sft_chat_322m_hf_q8_0.gguf` is stored under key `symon-322m-instruct/deploy/exports/gguf/sft_chat_322m_hf_q8_0.gguf`.
- **SHA-256 Metadata Safety (`X-Amz-Checksum-Sha256`).** `make sync-push` tags every object with its SHA-256 checksum header and refuses to silently overwrite if local bytes differ (`[CONFLICT]`).
- **Off-Disk Disaster Recovery (`make sync-cloud`).** Because `training/` and `engine/storage/minio-data/` share the same physical NVMe (`/dev/nvme0n1p3`), `make sync-cloud` mirrors checkpoints/exports off-disk to `symoncloud:SymonStack-MinIO-Backups` (`rclone`) so an NVMe failure doesn't wipe weights.
- **Never edit files directly inside `engine/storage/minio-data/`** — that directory contains MinIO's internal `.minio.sys` metadata and erasure/object layout. Always interact through `make sync-*` or `/home/google/go/bin/mc`.

## Everyday Commands (Run from `/home/google/SymonStack`)

```bash
make sync-verify           # Fast verify size + S3 X-Amz-Checksum-Sha256 metadata ([OK:SHA])
VERIFY_SHA256=1 make sync-verify  # Full byte-stream SHA-256 verification
make sync-push             # Upload new/missing weights safely (never clobbers conflicts)
make sync-pull             # Restore weights from MinIO to training/
make sync-cloud-dryrun     # Preview off-disk rclone upload to symoncloud:
make sync-cloud            # Mirror weights off-disk to symoncloud:SymonStack-MinIO-Backups
```

## Fresh-Shell Health Verification (Read-Only)

```bash
cd /home/google/SymonStack
systemctl --user show minio.service -p ActiveState -p MainPID -p FragmentPath -p ExecStart
/home/google/go/bin/mc admin info local --json | python3 -c 'import json,sys; d=json.load(sys.stdin)["info"]; print("mode="+d["mode"], "buckets="+str(d["buckets"]["count"]), "objects="+str(d["objects"]["count"]), "drives="+str([dr["endpoint"] for s in d["servers"] for dr in s["drives"]]))'
findmnt -no TARGET,SOURCE,FSTYPE,UUID -T /home/google/SymonStack/engine/storage/minio-data
make sync-verify
```
