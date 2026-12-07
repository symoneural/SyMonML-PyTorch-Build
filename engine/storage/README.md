# engine/storage — Self-Hosted MinIO S3 Object Storage (Port 9000 / Console 9001)

- **Role:** Headless S3 object storage server (runs natively via `systemd --user minio.service`)
- **S3 API:** `http://127.0.0.1:9000`
- **Web Console:** `http://127.0.0.1:9001`
- **Data Directory:** `/home/google/minio-data` (ext4 NVMe)
- **Credentials:** `/home/google/.config/minio/env` (`chmod 600`, outside Git)
- **Bucket:** `local/symon-model-training`
- **License boundary:** Runs strictly as an external process over HTTP S3 API — zero code linkage into `engine/api`, `bridges/`, or `portal/`.

## Operations
```bash
systemctl --user status minio.service
systemctl --user restart minio.service
/home/google/go/bin/mc ls --recursive --summarize local/symon-model-training
```
