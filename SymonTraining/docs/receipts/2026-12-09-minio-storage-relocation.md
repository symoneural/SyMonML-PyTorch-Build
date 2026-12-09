# MinIO Live Storage Relocation Receipt — 2026-12-09

## 1. Summary and Filesystem Identity

Relocated the live self-hosted MinIO backing store on **SYMON** (`machine-id: 16528b8b01044c3197f5b38bdc3e6a95`, kernel `7.1.13+deb14-amd64`) into the canonical SymonStack project tree using a metadata-preserving offline copy, keeping the original directory and unit file intact for rollback.

- **New Active MinIO Backing Store (real directory, not a symlink):** `/home/google/SymonStack/engine/storage/minio-data` (`dev:ino=66307:17707968`, `mode=775`, gitignored via anchored `/engine/storage/minio-data/` in [.gitignore](../../../.gitignore))
- **Temporary Rollback Copy (untouched, do NOT delete until cleanup is approved):** `/home/google/minio-data` (`dev:ino=66307:18757853`, `mode=775`)
- **Filesystem Identity (both paths + working `SymonTraining/` artifacts):** Mounted at `/home` → `/dev/nvme0n1p3` (`ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`, `151G` free after copy)
- **Same-Disk Warning:** Working checkpoints under `SymonTraining/`, the live MinIO backing store under `engine/storage/minio-data/`, and the temporary `/home/google/minio-data` rollback copy all reside on the **same physical NVMe partition (`/dev/nvme0n1p3`)**. They are **not** independent hardware backups against drive failure.
- **Unchanged Settings:** Loopback S3 API `http://127.0.0.1:9000`, Console `http://127.0.0.1:9001`, `mc` alias `local`, bucket `local/symon-model-training`, and host-only credentials in `/home/google/.config/minio/env` (`chmod 600`, never stored in Git or disclosed here).

---

## 2. Service Cutover Record

- **Pre-stop safety checks:** `0` active TCP connections on `:9000`/`:9001`, `0` running `sync_artifacts.sh` / `mc` / training processes, and `20/20` S3 object keys, sizes, ETags, and `lastModified` timestamps matched the pre-cutover baseline.
- **Unit backup preserved for rollback:** `/home/google/.config/systemd/user/minio.service.pre-move-20261209.bak`
- **Active systemd user unit:** `/home/google/.config/systemd/user/minio.service` (updated `ExecStart` data path only: `%h/minio-data` → `/home/google/SymonStack/engine/storage/minio-data`)
- **Outage window (`minio.service` only):** `2026-12-09T06:53:20Z` → `2026-12-09T06:55:09Z` (**`109.22s`**; `symonstack.service` PIDs `14473 / 14477 / 14478 / 14479 / 14480` were untouched throughout)
- **Process transition:** Old `PID 1474` → New `PID 30509` (`/home/google/go/bin/minio server /home/google/SymonStack/engine/storage/minio-data --address 127.0.0.1:9000 --console-address 127.0.0.1:9001`)
- **Live MinIO server report (`mc admin info local --json`):** `mode=online`, `buckets=1`, `objects=20`, single drive `endpoint="/home/google/SymonStack/engine/storage/minio-data"` (MinIO drive UUID `f412d2c5-4259-4dbd-8ab3-83d58a7c86bf`, `state="ok"`).

---

## 3. Verification Results (Offline Backing Tree + Post-Cutover S3 SHA-256)

- **Offline backing-tree copy (`cp -a`, `7.08s`) and parity verify (`101.39s`):** **`1,517/1,517` files** verified 100% identical in byte size, file mode, and SHA-256 against `/home/google/minio-data` before starting MinIO on the new root.
- **Post-cutover S3 SHA-256 verification (`mc cat local/symon-model-training/<key>`):** **`20/20` objects (`24,417,056,768` bytes / `22.74 GiB`)** matched pre-cutover sizes, ETags, and full SHA-256 digests (`0` missing, `0` extra, `0` mismatches):

| Object Key (`local/symon-model-training/...`) | Exact Size (Bytes) | Verified S3 SHA-256 | Result |
| :--- | ---: | :--- | :---: |
| `deploy/quant_serve_322m/exports/fineweb_322m_hf/model.safetensors` | `644,224,352` | `e12d4731fe2fb8b161b28cd21d6482f88e9f1e6f7180691001b489ee6b75ce86` | `MATCH` |
| `deploy/quant_serve_322m/exports/fineweb_322m_hf/pytorch_model.bin` | `644,280,587` | `7d1fe2f91e0767a6bc6c76d8d74384bada8b271e98e076c44b003ef3438801ef` | `MATCH` |
| `deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_f16.gguf` | `646,084,832` | `059da4f8d010449de699ec72b0751cad37afac348ccb2db9305a415db2ed117c` | `MATCH` |
| `deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q4_k_m.gguf` | `206,159,072` | `6fa52752b0b0df4024ceb2b0a42379ea4e915b8d2658e883ca68cd7b752b5aed` | `MATCH` |
| `deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q8_0.gguf` | `344,168,672` | `6c21492e8d5d9e3449d80e0693ed261df767e7d130361eab1d812f98887b8249` | `MATCH` |
| `learn_by_bin/fineweb_322m/checkpoints/best.pt` | `747,298,345` | `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a` | `MATCH` |
| `learn_by_bin/fineweb_322m/checkpoints/latest.pt` | `3,865,491,981` | `d3a533ea7ac7687e599f0763451ef77ed05076adb4ad9944cf2e5c2d58aa4cf8` | `MATCH` |
| `learn_by_bin/fineweb_322m/data/train.bin` | `5,000,000,000` | `0385bc5b28e3aba5d1d489f26791ada56cbfba7ce8290c0954e61bb846dd459f` | `MATCH` |
| `learn_by_bin/fineweb_322m/data/val.bin` | `10,000,000` | `58a333b48d0d99f34f1705bb243f110caa14ed8736bf487bb84e40394b6e8cc5` | `MATCH` |
| `learn_by_bin/tinystories_322m/checkpoints/best.pt` | `747,298,345` | `9b2d21aa5c1737bf5d45a52f59bd982c51dd42ebc651064835cd966c94026dda` | `MATCH` |
| `learn_by_bin/tinystories_322m/checkpoints/latest.pt` | `3,865,481,995` | `ba568d9b6a7bad7f8b9787b6a81a9f02607a41e2d59aa5001c4cff51db87c91b` | `MATCH` |
| `learn_by_bin/tinystories_322m/data/train.bin` | `947,984,012` | `b04350cd39c5737a936ea1221624fc8c070f9b70cebe6b9ee5aba91887c097cc` | `MATCH` |
| `learn_by_bin/tinystories_322m/data/val.bin` | `9,531,836` | `f0d47c000fdf2f7fbae1159832002b079a338cfde9ce4c5f65413da68386f5be` | `MATCH` |
| `learn_by_docs/tiny_shakespeare/checkpoints/best.pt` | `42,997,969` | `f5946d0082db3da9e6d1ec30292bdb2670ee9f621a7ba28d345163e5826fc810` | `MATCH` |
| `learn_by_docs/tiny_shakespeare/checkpoints/latest.pt` | `42,997,969` | `f5946d0082db3da9e6d1ec30292bdb2670ee9f621a7ba28d345163e5826fc810` | `MATCH` |
| `learn_by_interaction/checkpoints/best.pt` | `747,298,345` | `b30d2bb3f9b4c628345156672001344f6b646136d9177974e87d4138d313225a` | `MATCH` |
| `learn_by_interaction/checkpoints/latest.pt` | `1,288,475,723` | `046399e16455e20ba0372e455cd145127094500035ceee369b1e1672e99ff688` | `MATCH` |
| `learn_by_interaction/sft_chat_322m/checkpoints/best.pt` | `747,298,345` | `2d7382ded53550686778be32f3a88e09392c1910f76f35696e29b0830ec7ca28` | `MATCH` |
| `learn_by_interaction/sft_chat_322m/checkpoints/latest.pt` | `3,865,481,483` | `953f64a5afc22a7e06b564def8cbb256d1c402322aa90b27cec07581880ff86c` | `MATCH` |
| `learn_by_interaction/sft_chat_322m/data/sft_cache.pt` | `4,502,905` | `8be3be7287c375b11f488c6e7056904b67675e6b4ba4b3c92fdbaeff24aa5e21` | `MATCH` |

---

## 4. Fresh-Shell Verification and Rollback Procedures

### Verify Live Service, Path, Filesystem and Bucket (Read-Only)
```bash
cd /home/google/SymonStack
systemctl --user show minio.service -p ActiveState -p MainPID -p FragmentPath -p ExecStart
/home/google/go/bin/mc admin info local --json | python3 -c 'import json,sys; d=json.load(sys.stdin)["info"]; print("mode="+d["mode"], "buckets="+str(d["buckets"]["count"]), "objects="+str(d["objects"]["count"]), "drives="+str([dr["endpoint"] for s in d["servers"] for dr in s["drives"]]))'
readlink -f /home/google/SymonStack/engine/storage/minio-data
findmnt -no TARGET,SOURCE,FSTYPE,UUID -T /home/google/SymonStack/engine/storage/minio-data
make sync-verify
```
- **Expected result:** `ActiveState=active`, `ExecStart` serving `/home/google/SymonStack/engine/storage/minio-data` on `127.0.0.1:9000`, `mode=online buckets=1 objects=20 drives=['/home/google/SymonStack/engine/storage/minio-data']` (or `24` objects after the 4 `repro-36k` checkpoints are uploaded), `findmnt` showing `/home /dev/nvme0n1p3 ext4 8ae3fbb6-4851-4cdf-86da-037671ad2bb6`, and `make sync-verify` reporting `20/24` (or `24/24` post-upload).

### Roll Back to `/home/google/minio-data` (Only If No New Writes Have Landed on the New Store)
1. First check whether any new objects were written since cutover (`objects > 20` or timestamps after `2026-12-09T06:55:09Z`):
   `/home/google/go/bin/mc ls --recursive --json local/symon-model-training`
   - **If new writes have landed:** Do **not** blindly roll back over them — preserve both `/home/google/SymonStack/engine/storage/minio-data` and `/home/google/minio-data` and export/reconcile new objects via `mc cp` first.
2. If zero new writes landed and rollback is needed:
   ```bash
   systemctl --user stop minio.service
   cp -p /home/google/.config/systemd/user/minio.service.pre-move-20261209.bak \
         /home/google/.config/systemd/user/minio.service
   systemctl --user daemon-reload
   systemctl --user start minio.service
   /home/google/go/bin/mc admin info local --json
   ```

---

## 5. What Remains Before Removing Temporary Rollback `/home/google/minio-data`

Do **not** delete `/home/google/minio-data` (or `minio.service.pre-move-20261209.bak`) until:
1. You have confirmed a clean host reboot or service restart still starts `minio.service` cleanly on `/home/google/SymonStack/engine/storage/minio-data` and serves `local/symon-model-training`.
2. You have completed any pending checkpoint uploads (e.g., the 4 `repro-36k` checkpoints) and verified `make sync-verify` passes `24/24`.
3. You explicitly approve removing the temporary rollback copy `/home/google/minio-data` (reclaiming `~23 GiB` on `/dev/nvme0n1p3`).
4. *(Separate durability note: for true hardware-failure backup off `/dev/nvme0n1p3`, mirror `local/symon-model-training` to a separate physical drive or external S3 target.)*
