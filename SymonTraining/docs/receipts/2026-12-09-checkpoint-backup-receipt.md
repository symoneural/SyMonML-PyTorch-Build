# Local SymonStack Checkpoint Backup Receipt — 2026-12-09

## 1. Execution Context and Safety Proofs

- **Host / Machine ID / Disk:** `symon` / `16528b8b01044c3197f5b38bdc3e6a95` / `/home` on `/dev/nvme0n1p3` (`ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`)
- **MinIO Target Verified Before Upload:** `mc` alias `local` → `http://127.0.0.1:9000` (`s3v4`), bucket `local/symon-model-training`, live `minio.service` (`PID 30509`) backed by `/home/google/SymonStack/engine/storage/minio-data` (following [2026-12-09-minio-storage-relocation.md](2026-12-09-minio-storage-relocation.md))
- **Disk Headroom:** `150.70 GiB` free before upload → `142.07 GiB` free after uploading `8.59 GiB` (`4` checkpoints)
- **Same-Disk Durability Warning:** Local working checkpoints under `SymonTraining/`, the live MinIO backing store under `engine/storage/minio-data/`, and the temporary rollback copy `/home/google/minio-data` all share **one physical NVMe partition (`/dev/nvme0n1p3`)**. They do **not** protect against NVMe drive failure; off-disk or external S3 mirroring is required for hardware-failure durability.
- **Server-Enforced Create-Only Verification (Pre-Upload):**
  - Installed MinIO binary: `/home/google/go/bin/minio` (`github.com/minio/minio v0.0.0-20260212201848-7aac2a2c5b7c`, Go `1.24.4`).
  - Tested on an isolated ephemeral `/tmp` instance of `/home/google/go/bin/minio` prior to touching live storage:
    - Single-part `PutObject` with `If-None-Match: *` + `x-amz-checksum-sha256`: new key returned `200 OK`; duplicate write returned `412 Precondition Failed` with existing bytes unchanged.
    - Multipart `CompleteMultipartUpload` with `If-None-Match: *`: new key returned `200 OK`; duplicate completion returned `412 Precondition Failed` with existing bytes unchanged.
  - All 4 `repro-36k` checkpoints (`712.68 MiB` and `3.60 GiB`, each `< 5 GiB` S3 single-part max) were uploaded via atomic single-part `PutObject` with `If-None-Match: *` and `x-amz-checksum-sha256` (no bulk push, no `FORCE=1`, no deletes, no direct backing-tree writes), preserving both `baseline-a` and `baseline-b` run paths independently.

---

## 2. Complete Track-by-Track Backup Inventory (`24` Backed-Up Artifacts, `31.33 GiB`)

- **Totals measured on `local/symon-model-training` (`mc ls --recursive --json`):** **`24` objects**, **`33,642,616,424` bytes (`31.33 GiB`)**, **`0` conflicts**, **`0` missing**, **`0` SHA-256 mismatches**.
- **Breakdown by verification method:**
  - `NEW_CREATE_ONLY_S3_GET_SHA256` (`4` objects, `9,225,559,656` bytes / `8.59 GiB`): uploaded in this pass with `If-None-Match: *` + `x-amz-checksum-sha256` and verified via immediate full S3 `GET` SHA-256 readback against stable local files.
  - `EXISTING_RECEIPT_ETAG+LOCAL_SHA256` (`20` objects, `24,417,056,768` bytes / `22.74 GiB`): verified unchanged on S3 (exact byte size & `ETag` match against [2026-12-09-minio-storage-relocation.md](2026-12-09-minio-storage-relocation.md)) and verified directly by fresh local `SHA-256` match against the post-move S3 `SHA-256`.

### A. Tracks with Backed-Up Checkpoints, Shards and Exports (`6` Tracks)

| Track | Local Path (under `/home/google/SymonStack/`) | MinIO Key (`local/symon-model-training/...`) | Size (Bytes) | Verified SHA-256 | Status |
| :--- | :--- | :--- | ---: | :--- | :--- |
| `learn_by_bin/fineweb_322m` | `SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt` | `learn_by_bin/fineweb_322m/checkpoints/best.pt` | `747,298,345` | `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/fineweb_322m` | `SymonTraining/learn_by_bin/fineweb_322m/checkpoints/latest.pt` | `learn_by_bin/fineweb_322m/checkpoints/latest.pt` | `3,865,491,981` | `d3a533ea7ac7687e599f0763451ef77ed05076adb4ad9944cf2e5c2d58aa4cf8` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/fineweb_322m` | `SymonTraining/learn_by_bin/fineweb_322m/data/train.bin` | `learn_by_bin/fineweb_322m/data/train.bin` | `5,000,000,000` | `0385bc5b28e3aba5d1d489f26791ada56cbfba7ce8290c0954e61bb846dd459f` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/fineweb_322m` | `SymonTraining/learn_by_bin/fineweb_322m/data/val.bin` | `learn_by_bin/fineweb_322m/data/val.bin` | `10,000,000` | `58a333b48d0d99f34f1705bb243f110caa14ed8736bf487bb84e40394b6e8cc5` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/tinystories_322m` | `SymonTraining/learn_by_bin/tinystories_322m/checkpoints/best.pt` | `learn_by_bin/tinystories_322m/checkpoints/best.pt` | `747,298,345` | `9b2d21aa5c1737bf5d45a52f59bd982c51dd42ebc651064835cd966c94026dda` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/tinystories_322m` | `SymonTraining/learn_by_bin/tinystories_322m/checkpoints/latest.pt` | `learn_by_bin/tinystories_322m/checkpoints/latest.pt` | `3,865,481,995` | `ba568d9b6a7bad7f8b9787b6a81a9f02607a41e2d59aa5001c4cff51db87c91b` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/tinystories_322m` | `SymonTraining/learn_by_bin/tinystories_322m/data/train.bin` | `learn_by_bin/tinystories_322m/data/train.bin` | `947,984,012` | `b04350cd39c5737a936ea1221624fc8c070f9b70cebe6b9ee5aba91887c097cc` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_bin/tinystories_322m` | `SymonTraining/learn_by_bin/tinystories_322m/data/val.bin` | `learn_by_bin/tinystories_322m/data/val.bin` | `9,531,836` | `f0d47c000fdf2f7fbae1159832002b079a338cfde9ce4c5f65413da68386f5be` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_docs/tiny_shakespeare` | `SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/best.pt` | `learn_by_docs/tiny_shakespeare/checkpoints/best.pt` | `42,997,969` | `f5946d0082db3da9e6d1ec30292bdb2670ee9f621a7ba28d345163e5826fc810` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_docs/tiny_shakespeare` | `SymonTraining/learn_by_docs/tiny_shakespeare/checkpoints/latest.pt` | `learn_by_docs/tiny_shakespeare/checkpoints/latest.pt` | `42,997,969` | `f5946d0082db3da9e6d1ec30292bdb2670ee9f621a7ba28d345163e5826fc810` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_interaction` (live-teach) | `SymonTraining/learn_by_interaction/checkpoints/best.pt` | `learn_by_interaction/checkpoints/best.pt` | `747,298,345` | `b30d2bb3f9b4c628345156672001344f6b646136d9177974e87d4138d313225a` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_interaction` (live-teach) | `SymonTraining/learn_by_interaction/checkpoints/latest.pt` | `learn_by_interaction/checkpoints/latest.pt` | `1,288,475,723` | `046399e16455e20ba0372e455cd145127094500035ceee369b1e1672e99ff688` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (Dec 7 smoke) | `SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/best.pt` | `learn_by_interaction/sft_chat_322m/checkpoints/best.pt` | `747,298,345` | `2d7382ded53550686778be32f3a88e09392c1910f76f35696e29b0830ec7ca28` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (Dec 7 smoke) | `SymonTraining/learn_by_interaction/sft_chat_322m/checkpoints/latest.pt` | `learn_by_interaction/sft_chat_322m/checkpoints/latest.pt` | `3,865,481,483` | `953f64a5afc22a7e06b564def8cbb256d1c402322aa90b27cec07581880ff86c` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (Dec 7 smoke) | `SymonTraining/learn_by_interaction/sft_chat_322m/data/sft_cache.pt` | `learn_by_interaction/sft_chat_322m/data/sft_cache.pt` | `4,502,905` | `8be3be7287c375b11f488c6e7056904b67675e6b4ba4b3c92fdbaeff24aa5e21` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (`repro-36k` Baseline A) | `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt` | `learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt` | `747,298,345` | `212a142421f408a1b9ff84141b0da0d0fc1f3d60e3ccf978e5f6a542fec508fd` | `BACKED_UP` (`NEW_CREATE_ONLY_S3_GET_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (`repro-36k` Baseline A) | `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/latest.pt` | `learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/latest.pt` | `3,865,481,483` | `68e56fce891b2c14b7a55fd10f88b70af81a0387a0ab42d60b9105bc8ff9fab3` | `BACKED_UP` (`NEW_CREATE_ONLY_S3_GET_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (`repro-36k` Baseline B) | `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/best.pt` | `learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/best.pt` | `747,298,345` | `212a142421f408a1b9ff84141b0da0d0fc1f3d60e3ccf978e5f6a542fec508fd` | `BACKED_UP` (`NEW_CREATE_ONLY_S3_GET_SHA256`) |
| `learn_by_interaction/sft_chat_322m` (`repro-36k` Baseline B) | `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/latest.pt` | `learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/latest.pt` | `3,865,481,483` | `68e56fce891b2c14b7a55fd10f88b70af81a0387a0ab42d60b9105bc8ff9fab3` | `BACKED_UP` (`NEW_CREATE_ONLY_S3_GET_SHA256`) |
| `deploy/quant_serve_322m` (HF export) | `SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/model.safetensors` | `deploy/quant_serve_322m/exports/fineweb_322m_hf/model.safetensors` | `644,224,352` | `e12d4731fe2fb8b161b28cd21d6482f88e9f1e6f7180691001b489ee6b75ce86` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `deploy/quant_serve_322m` (HF export) | `SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/pytorch_model.bin` | `deploy/quant_serve_322m/exports/fineweb_322m_hf/pytorch_model.bin` | `644,280,587` | `7d1fe2f91e0767a6bc6c76d8d74384bada8b271e98e076c44b003ef3438801ef` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `deploy/quant_serve_322m` (GGUF export) | `SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_f16.gguf` | `deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_f16.gguf` | `646,084,832` | `059da4f8d010449de699ec72b0751cad37afac348ccb2db9305a415db2ed117c` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `deploy/quant_serve_322m` (GGUF export) | `SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q4_k_m.gguf` | `deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q4_k_m.gguf` | `206,159,072` | `6fa52752b0b0df4024ceb2b0a42379ea4e915b8d2658e883ca68cd7b752b5aed` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |
| `deploy/quant_serve_322m` (GGUF export) | `SymonTraining/deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q8_0.gguf` | `deploy/quant_serve_322m/exports/gguf/fineweb_322m_hf_q8_0.gguf` | `344,168,672` | `6c21492e8d5d9e3449d80e0693ed261df767e7d130361eab1d812f98887b8249` | `BACKED_UP` (`EXISTING_RECEIPT_ETAG+LOCAL_SHA256`) |

### B. Planned Tracks with No Checkpoint Yet (`7` Tracks — Normal, Not Failed Uploads)

| Track | Local Path | Backup Key | Status |
| :--- | :--- | :--- | :--- |
| `learn_by_bin/long_context_322m` | `SymonTraining/learn_by_bin/long_context_322m/` | *(none)* | `NO_CHECKPOINT_YET` |
| `learn_by_bin/moe_sparse_600m` | `SymonTraining/learn_by_bin/moe_sparse_600m/` | *(none)* | `NO_CHECKPOINT_YET` |
| `learn_by_docs/custom_docs_lora` | `SymonTraining/learn_by_docs/custom_docs_lora/` | *(none)* | `NO_CHECKPOINT_YET` |
| `learn_by_docs/synthetic_textbooks` | `SymonTraining/learn_by_docs/synthetic_textbooks/` | *(none)* | `NO_CHECKPOINT_YET` |
| `learn_by_code/code_lora_322m` | `SymonTraining/learn_by_code/code_lora_322m/` | *(none)* | `NO_CHECKPOINT_YET` |
| `learn_by_code/reasoning_grpo_322m` | `SymonTraining/learn_by_code/reasoning_grpo_322m/` | *(none)* | `NO_CHECKPOINT_YET` |
| `learn_by_interaction/dpo_align_322m` | `SymonTraining/learn_by_interaction/dpo_align_322m/` | *(none)* | `NO_CHECKPOINT_YET` |

### C. Local Files Outside `sync_artifacts.sh`'s `*.pt/*.bin/*.safetensors/*.gguf` Scope (Not Uploaded)

Listed separately for completeness; none were uploaded in this checkpoint-backup pass:
- **Pinned public UltraChat `8049631` Parquet shards (`698.1 MiB`, gitignored, reproducible from HF rev `8049631c405ae6576f93f445c6b8166f76f5505a`):** `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/shards/train_sft-0000{0,1,2}-of-00003-*.parquet`
- **Frozen split & manifests (`15.3 MiB`, gitignored):** `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/{ultrachat.json,ultrachat.sha256,shards_manifest.json,shards_manifest.in-project.json,RELOCATED-PATHS.json}`
- **Repro-36k run manifests, results & logs (gitignored):** `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-{a,b}/{manifest.json,result.json,training.log,checkpoints/run_summary.json}`
- **TensorBoard event files & training logs:** `SymonTraining/learn_by_bin/{fineweb_322m,tinystories_322m}/runs/*`
- **HF export small tokenizer/config JSONs:** `SymonTraining/deploy/quant_serve_322m/exports/fineweb_322m_hf/{config.json,generation_config.json,merges.txt,tokenizer.json,tokenizer_config.json,vocab.json}`
- **Git-tracked small text corpus:** `SymonTraining/learn_by_docs/tiny_shakespeare/data/tiny_shakespeare.txt` (`1.1 MiB`, tracked in Git)

---

## 3. Fresh-Shell Read-Only Verification Commands and Expected Results

```bash
cd /home/google/SymonStack

# 1. Confirm live MinIO root and filesystem UUID:
systemctl --user show minio.service -p ActiveState -p MainPID -p ExecStart
/home/google/go/bin/mc admin info local --json | python3 -c 'import json,sys; d=json.load(sys.stdin)["info"]; print("mode="+d["mode"], "buckets="+str(d["buckets"]["count"]), "drives="+str([dr["endpoint"] for s in d["servers"] for dr in s["drives"]]))'
findmnt -no TARGET,SOURCE,FSTYPE,UUID -T /home/google/SymonStack/engine/storage/minio-data

# 2. Fast SIZE-ONLY parity check across all 24 artifacts (does NOT compare SHA-256):
make sync-verify

# 3. Authoritative bucket count & total size:
/home/google/go/bin/mc ls --recursive --summarize local/symon-model-training | tail -n 3

# 4. Content SHA-256 check through S3 for the 4 repro-36k checkpoints:
for rel in \
  learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/best.pt \
  learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-a/checkpoints/latest.pt \
  learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/best.pt \
  learn_by_interaction/sft_chat_322m/runs/repro-36k/baseline-b/checkpoints/latest.pt; do
  printf '%s  %s\n' "$(/home/google/go/bin/mc cat "local/symon-model-training/$rel" | sha256sum | awk '{print $1}')" "$rel"
done
```

**Expected results:**
1. `ActiveState=active`, `mode=online buckets=1 drives=['/home/google/SymonStack/engine/storage/minio-data']`, `/home /dev/nvme0n1p3 ext4 8ae3fbb6-4851-4cdf-86da-037671ad2bb6`.
2. `make sync-verify` *(size-only)* exits `0` with `Verified: 24/24 matched (31.33 GiB total), 0 failed.`
3. `mc ls --recursive --summarize` reports `Total Objects: 24` and `Total Size: 31 GiB` (`33,642,616,424` bytes).
4. Both `best.pt` print `212a142421f408a1b9ff84141b0da0d0fc1f3d60e3ccf978e5f6a542fec508fd` and both `latest.pt` print `68e56fce891b2c14b7a55fd10f88b70af81a0387a0ab42d60b9105bc8ff9fab3`.
