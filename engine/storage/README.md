# engine/storage — Self-Hosted MinIO S3 Object Storage (Port 9000 / Console 9001)

- **Role:** Headless S3 object storage server (runs natively via `systemd --user minio.service`)
- **Operations Runbook:** [PROJECT-MAP.md — Runbook F](../../PROJECT-MAP.md#8-runbook-f-minio-s3-artifact-sync)
- **Relocation & 20/20 S3 SHA-256 Receipt:** [2026-12-09-minio-storage-relocation.md](../../SymonTraining/docs/receipts/2026-12-09-minio-storage-relocation.md)
- **S3 API:** `http://127.0.0.1:9000`
- **Web Console:** `http://127.0.0.1:9001`
- **Active Backing Store (real directory, gitignored via `/engine/storage/minio-data/`):** `/home/google/SymonStack/engine/storage/minio-data` (`/dev/nvme0n1p3`, `ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`)
- **Temporary Rollback Copy (do not delete until explicitly approved):** `/home/google/minio-data` (unit backup: `/home/google/.config/systemd/user/minio.service.pre-move-20261209.bak`)
- **Credentials:** `/home/google/.config/minio/env` (`chmod 600`, host-only, outside Git)
- **Bucket / Alias:** `local/symon-model-training` (`mc` alias `local` → `http://127.0.0.1:9000`)
- **License boundary:** Runs strictly as an external process over HTTP S3 API — zero code linkage into `engine/api`, `bridges/`, or `portal/`.

## Working Checkpoints vs. MinIO Backing Data

- **Working project artifacts** (`*.pt`, `*.bin`, `*.safetensors`, `*.gguf`) live under `SymonTraining/` and are synced to/from MinIO strictly through `make sync-verify` / `make sync-push` / `make sync-pull` ([SymonTraining/sync_artifacts.sh](../../SymonTraining/sync_artifacts.sh)) or `/home/google/go/bin/mc`.
- **Never edit, copy, or delete files directly inside `engine/storage/minio-data/`** — that directory contains MinIO's internal `.minio.sys` metadata and object layout.
- **Same-disk note:** `SymonTraining/`, `engine/storage/minio-data/`, and temporary rollback `/home/google/minio-data` all reside on the **same NVMe partition (`/dev/nvme0n1p3`)** and are **not** independent hardware backups against disk failure.

## Fresh-Shell Verification (Read-Only)
```bash
cd /home/google/SymonStack
systemctl --user show minio.service -p ActiveState -p MainPID -p FragmentPath -p ExecStart
/home/google/go/bin/mc admin info local --json | python3 -c 'import json,sys; d=json.load(sys.stdin)["info"]; print("mode="+d["mode"], "buckets="+str(d["buckets"]["count"]), "objects="+str(d["objects"]["count"]), "drives="+str([dr["endpoint"] for s in d["servers"] for dr in s["drives"]]))'
findmnt -no TARGET,SOURCE,FSTYPE,UUID -T /home/google/SymonStack/engine/storage/minio-data
make sync-verify
```

## Rollback to `/home/google/minio-data` (If Zero New Writes Landed)
Check `/home/google/go/bin/mc ls --recursive --json local/symon-model-training` first. If new writes landed after cutover, preserve both directories instead of rolling back blindly. Otherwise:
```bash
systemctl --user stop minio.service
cp -p /home/google/.config/systemd/user/minio.service.pre-move-20261209.bak \
      /home/google/.config/systemd/user/minio.service
systemctl --user daemon-reload
systemctl --user start minio.service
/home/google/go/bin/mc admin info local --json
```
