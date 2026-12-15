# MinIO Production Recovery & SymonCloud Backup Receipt

- **Updated (UTC):** `2026-12-13T13:26:48Z`
- **Stranded Source Store (`/home/google/SymonStack/engine/storage/minio-data`):** Preserved untouched pending separate removal authorization

## 1. Live MinIO Destination Parity (`local/symon-model-training` -> `/MinIO/minio-data`)

- **Verified (UTC):** `2026-12-13T09:01:56Z`
- **Expected Objects:** `78` | **Live Verified Objects:** `78`
- **Total Verified Bytes:** `73,015,748,650` (`68.0 GiB`)
- **Missing Keys:** `0` | **Mismatches:** `0` | **Unexpected Extra Live Keys:** `0`
- **Full Byte-Stream SHA-256 Result:** `PASS`

## 2. SymonCloud Off-Disk Backup Parity (`symoncloud:SymonStack-MinIO-Backups/symon-model-training`)

- **Verified (UTC):** `2026-12-13T13:26:48Z`
- **Target:** `symoncloud:SymonStack-MinIO-Backups/symon-model-training`
- **Expected Objects:** `78` | **Cloud Verified Objects:** `78`
- **Total Cloud Bytes:** `73,015,748,650` (`68.0 GiB`)
- **Missing Keys:** `0` | **SHA-256 / Size Mismatches:** `0`
- **Server-Side Google Drive SHA-256 Verification Result:** `PASS`
