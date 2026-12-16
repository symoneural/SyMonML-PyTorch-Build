# MinIO Non-Destructive Recovery Verification & Runbook

- **Generated (UTC):** `2026-12-13T08:06:14Z`
- **Verification Mode:** `protected-copy` + ephemeral `minio server` (`127.0.0.1` loopback) + full stream `mc cat` SHA-256 verification
- **Bucket:** `symon-model-training`

## 1. Verified Source & Target Inventory

| Store | Location | Objects | Logical Size (GiB) | SHA-256 Stream Verification | Status |
| :--- | :--- | ---: | ---: | :---: | :--- |
| **Stranded Pre-Cutover Store** | `/home/google/SymonStack/engine/storage/minio-data` | `55` | `67.4` | `55/55` streamed (`3/3` single-part S3 header parity; `52` multipart composite) | Preserved untouched (`no overwrite`) |
| **Live Post-Cutover MinIO** | `local/symon-model-training` (`/MinIO/minio-data`) | `0` | `0.0` | `0/0` | Online |
| **Local Training Weights** | `/home/google/SymonStack/training` | `23` | `0.6` | `23/23` hashed | Preserved on internal NVMe |

## 2. Deterministic Checksum Parity Summary

- **Total Unique Artifact Keys Across All Three Sources:** `78`
- **Recoverable Exclusively from Stranded Store:** `55`
- **Present in Both Stranded & Local with Identical SHA-256:** `0`
- **Local Training Weights Not in Live MinIO Yet:** `23`
- **Already Present in Live MinIO with Identical SHA-256:** `0`
- **Checksum Conflicts (`differing SHA-256`):** `0`

## 3. Authorized Production Recovery Execution (Manual Approval Gate)

Do **not** delete `/home/google/SymonStack/engine/storage/minio-data` before executing recovery and confirming live SHA-256 parity:

```bash
# 1. Re-verify source parity cleanly before live recovery (non-destructive)
cd /home/google/SymonStack && .venv/bin/python -m shared.storage.minio_recovery --verify-source

# 2. After explicit owner approval, restore all verified missing objects to local/symon-model-training
#    without overwriting any existing live object or modifying source backup files:
cd /home/google/SymonStack && .venv/bin/python -m shared.storage.minio_recovery --apply --confirm-live-recovery

# 3. Confirm full byte-stream SHA-256 verification against live MinIO and mirror to SymonCloud
VERIFY_SHA256=1 make sync-verify
make sync-cloud
```

## 4. Per-Object Parity Table

| Key | Classification | Size (Bytes) | Verified SHA-256 (Prefix) |
| :--- | :--- | ---: | :--- |
| `engines/latent_diffusion/core/symon_unet_core.safetensors` | `local_weights_unsynced` | `350104` | `1855e5ac41ed54e1...` |
| `engines/latent_diffusion/core/symon_vae_core.safetensors` | `local_weights_unsynced` | `69438` | `c8feb0ebc4945ebb...` |
| `engines/vision_cnn/core/symon_vision_core.safetensors` | `local_weights_unsynced` | `113880` | `3bafadeaf6f93dd0...` |
| `symon-14b-coder/shared_4k_pool/train_4k_blocks.pt` | `local_weights_unsynced` | `196839357` | `84f019e9311dcb57...` |
| `symon-27b/checkpoints/symon_27b_lora/adapter_model.safetensors` | `local_weights_unsynced` | `435280528` | `9bb9aae15cd66153...` |
| `symon-322m-instruct/align/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `b30d2bb3f9b4c628...` |
| `symon-322m-instruct/align/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `1288475723` | `046399e16455e20b...` |
| `symon-322m-instruct/align/dpo/data/dpo_commercial_cache.pt` | `recoverable_from_stranded_only` | `50186939` | `defb9859ad4edd37...` |
| `symon-322m-instruct/align/dpo/runs/coder-dpo/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `a728af3d55efa1c8...` |
| `symon-322m-instruct/align/dpo/runs/coder-dpo/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `9070c0a1c1f26040...` |
| `symon-322m-instruct/deploy/exports/fineweb_322m_hf/model.safetensors` | `recoverable_from_stranded_only` | `644224352` | `e12d4731fe2fb8b1...` |
| `symon-322m-instruct/deploy/exports/fineweb_322m_hf/pytorch_model.bin` | `recoverable_from_stranded_only` | `644280587` | `7d1fe2f91e0767a6...` |
| `symon-322m-instruct/deploy/exports/gguf/fineweb_322m_hf_f16.gguf` | `recoverable_from_stranded_only` | `646084832` | `059da4f8d010449d...` |
| `symon-322m-instruct/deploy/exports/gguf/fineweb_322m_hf_q4_k_m.gguf` | `recoverable_from_stranded_only` | `206159072` | `6fa52752b0b0df40...` |
| `symon-322m-instruct/deploy/exports/gguf/fineweb_322m_hf_q8_0.gguf` | `recoverable_from_stranded_only` | `344168672` | `6c21492e8d5d9e34...` |
| `symon-322m-instruct/deploy/exports/gguf/sft_chat_322m_hf_f16.gguf` | `recoverable_from_stranded_only` | `646084832` | `425c8f8e3d78cbe6...` |
| `symon-322m-instruct/deploy/exports/gguf/sft_chat_322m_hf_q4_k_m.gguf` | `recoverable_from_stranded_only` | `206159072` | `8c44c3c19b4fbde3...` |
| `symon-322m-instruct/deploy/exports/gguf/sft_chat_322m_hf_q8_0.gguf` | `recoverable_from_stranded_only` | `344168672` | `043ef5e2d2a61797...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_coder_dpo_hf_f16.gguf` | `recoverable_from_stranded_only` | `646085376` | `5b11ae6c6c609e9c...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_coder_dpo_hf_q4_k_m.gguf` | `recoverable_from_stranded_only` | `206159616` | `ef3393ca1fd209ce...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_coder_dpo_hf_q8_0.gguf` | `recoverable_from_stranded_only` | `344169216` | `f9fb748fe481300a...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_coder_hf_f16.gguf` | `recoverable_from_stranded_only` | `646085376` | `614a303f8bad9316...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_coder_hf_q4_k_m.gguf` | `recoverable_from_stranded_only` | `206159616` | `d4679e3d95413d44...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_coder_hf_q8_0.gguf` | `recoverable_from_stranded_only` | `344169216` | `90a00394415e484f...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_instruct_4k_hf_f16.gguf` | `recoverable_from_stranded_only` | `646085376` | `87959cd9431dfe6e...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_instruct_4k_hf_q4_k_m.gguf` | `recoverable_from_stranded_only` | `206159616` | `4b90c6d7cdb69a06...` |
| `symon-322m-instruct/deploy/exports/gguf/symon_322m_instruct_4k_hf_q8_0.gguf` | `recoverable_from_stranded_only` | `344169216` | `79f15869027a625e...` |
| `symon-322m-instruct/deploy/exports/sft_chat_322m_hf/model.safetensors` | `recoverable_from_stranded_only` | `644224352` | `061bbde03373e543...` |
| `symon-322m-instruct/deploy/exports/symon_322m_coder_dpo_hf/model.safetensors` | `recoverable_from_stranded_only` | `644224544` | `cc6f9d0561661e96...` |
| `symon-322m-instruct/deploy/exports/symon_322m_coder_hf/model.safetensors` | `recoverable_from_stranded_only` | `644224536` | `0d1cf407b82f8d7a...` |
| `symon-322m-instruct/deploy/exports/symon_322m_instruct_4k_hf/model.safetensors` | `recoverable_from_stranded_only` | `644224544` | `8875dad8d446d1ed...` |
| `symon-322m-instruct/labs/long_context/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `9a2ca018d2870723...` |
| `symon-322m-instruct/labs/long_context/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865491981` | `51b0f0c5e8da21b0...` |
| `symon-322m-instruct/labs/tiny_shakespeare/checkpoints/best.pt` | `recoverable_from_stranded_only` | `42997969` | `f5946d0082db3da9...` |
| `symon-322m-instruct/labs/tiny_shakespeare/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `42997969` | `f5946d0082db3da9...` |
| `symon-322m-instruct/labs/tinystories/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `9b2d21aa5c1737bf...` |
| `symon-322m-instruct/labs/tinystories/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481995` | `ba568d9b6a7bad7f...` |
| `symon-322m-instruct/labs/tinystories/data/train.bin` | `recoverable_from_stranded_only` | `947984012` | `b04350cd39c5737a...` |
| `symon-322m-instruct/labs/tinystories/data/val.bin` | `recoverable_from_stranded_only` | `9531836` | `f0d47c000fdf2f7f...` |
| `symon-322m-instruct/pretrain/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `aa7df6d570f62400...` |
| `symon-322m-instruct/pretrain/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865491981` | `d3a533ea7ac7687e...` |
| `symon-322m-instruct/pretrain/data/train.bin` | `recoverable_from_stranded_only` | `5000000000` | `0385bc5b28e3aba5...` |
| `symon-322m-instruct/pretrain/data/val.bin` | `recoverable_from_stranded_only` | `10000000` | `58a333b48d0d99f3...` |
| `symon-322m-instruct/sft/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `2d7382ded5355068...` |
| `symon-322m-instruct/sft/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `953f64a5afc22a7e...` |
| `symon-322m-instruct/sft/data/sft_cache.pt` | `recoverable_from_stranded_only` | `4502905` | `8be3be7287c375b1...` |
| `symon-322m-instruct/sft/data/sft_coder_4k_cache.pt` | `recoverable_from_stranded_only` | `289737199` | `9dff79b57b5aa8e5...` |
| `symon-322m-instruct/sft/data/sft_instruct_4k_cache.pt` | `recoverable_from_stranded_only` | `232152065` | `d57f48499fa43d3f...` |
| `symon-322m-instruct/sft/runs/commercial-7h/continue-2280-20261209-164739/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `9552be2f816fb0b0...` |
| `symon-322m-instruct/sft/runs/commercial-7h/continue-3040-20261209-232515/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `c20c2d1f7128b530...` |
| `symon-322m-instruct/sft/runs/commercial-7h/manual-20261209-104626/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `ec17e4b111c0a6ab...` |
| `symon-322m-instruct/sft/runs/commercial-7h/manual-20261209-104626/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `e179e6ec5b912d6d...` |
| `symon-322m-instruct/sft/runs/repro-36k/baseline-a/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `212a142421f408a1...` |
| `symon-322m-instruct/sft/runs/repro-36k/baseline-a/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `68e56fce891b2c14...` |
| `symon-322m-instruct/sft/runs/repro-36k/baseline-b/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `212a142421f408a1...` |
| `symon-322m-instruct/sft/runs/repro-36k/baseline-b/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `68e56fce891b2c14...` |
| `symon-322m-instruct/sft/runs/symon-322m-coder/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `e79d29a22fadd34a...` |
| `symon-322m-instruct/sft/runs/symon-322m-coder/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `464321ed1a2d7412...` |
| `symon-322m-instruct/sft/runs/symon-322m-instruct-4k/checkpoints/best.pt` | `recoverable_from_stranded_only` | `747298345` | `f1cd5accbbecaf39...` |
| `symon-322m-instruct/sft/runs/symon-322m-instruct-4k/checkpoints/latest.pt` | `recoverable_from_stranded_only` | `3865481483` | `fbcf8a91211d9d50...` |
| `symon-generate/checkpoints/best.pt` | `local_weights_unsynced` | `429051` | `fefe0805e6927fed...` |
| `symon-generate/checkpoints/latest.pt` | `local_weights_unsynced` | `846457` | `2699173b3c81c18e...` |
| `symon-generate/exports/symon-generate.safetensors` | `local_weights_unsynced` | `419838` | `de4d503e514ac096...` |
| `symon-generate/exports/symon_unet_core.safetensors` | `local_weights_unsynced` | `350112` | `8aab2b79923d100f...` |
| `symon-generate/exports/symon_vae_core.safetensors` | `local_weights_unsynced` | `69438` | `c6abea1f91abf7c3...` |
| `symon-restyle/checkpoints/best.pt` | `local_weights_unsynced` | `429051` | `a7f1ad262649b711...` |
| `symon-restyle/checkpoints/latest.pt` | `local_weights_unsynced` | `846457` | `c7d6ecadbec10eb9...` |
| `symon-restyle/exports/symon-restyle.safetensors` | `local_weights_unsynced` | `419838` | `381e2997a61cec61...` |
| `symon-restyle/exports/symon_unet_core.safetensors` | `local_weights_unsynced` | `350104` | `191cfb4e34e04b85...` |
| `symon-restyle/exports/symon_vae_core.safetensors` | `local_weights_unsynced` | `69438` | `dbb10001a1572879...` |
| `symon-sticker/checkpoints/best.pt` | `local_weights_unsynced` | `625681` | `e79e67e7c9624ae3...` |
| `symon-sticker/checkpoints/latest.pt` | `local_weights_unsynced` | `3724857` | `92291f886590f4f8...` |
| `symon-sticker/exports/symon-sticker.safetensors` | `local_weights_unsynced` | `611080` | `f11e2681ff046841...` |
| `symon-sticker/exports/symon_vision_core.safetensors` | `local_weights_unsynced` | `113880` | `e4862701e59c7fed...` |
| `symon-upscale/checkpoints/best.pt` | `local_weights_unsynced` | `246337` | `26bae02aa164a1fb...` |
| `symon-upscale/checkpoints/latest.pt` | `local_weights_unsynced` | `1078623` | `b95075976f50ee9c...` |
| `symon-upscale/exports/symon-upscale.safetensors` | `local_weights_unsynced` | `232814` | `0053c38ea4136d34...` |
| `symon-upscale/exports/symon_vision_core.safetensors` | `local_weights_unsynced` | `113880` | `d293a638d9e5f839...` |
