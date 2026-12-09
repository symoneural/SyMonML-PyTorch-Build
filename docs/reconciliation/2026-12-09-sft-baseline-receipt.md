# Local 36k → Chat SFT Reproducible Baseline Receipt — 2026-12-09

## 1. Execution Context & Code Provenance

- **Host / Machine ID / Disk:** `symon` / `16528b8b01044c3197f5b38bdc3e6a95` / `/home` on `/dev/nvme0n1p3` (`ext4`, UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`)
- **Worktree:** `/home/google/SymonStack-reconcile-20261208`
- **Branch:** `reconcile/2026-12-08-integration`
- **Runner Commit SHA (fixed across both runs):** `8e9bbdea2302ce40b19a2864812a2587ea417e20`
- **Python Environment:** `/home/google/SymonStack/.venv/bin/python` (`Python 3.13.5`, `PyTorch 2.15.0+cu132`, `CUDA 13.2`)
- **GPU:** `NVIDIA GeForce RTX 5070 Ti` (driver `615.71.10`, `15,628 MiB` free at start; serving model untouched)
- **Input Checkpoint (read-only, unchanged):**
  - Path: `/home/google/SymonStack/SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt`
  - SHA-256: `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a`
- **Determinism Settings:** `SEED=42`, `PYTHONHASHSEED=42`, `CUBLAS_WORKSPACE_CONFIG=:4096:8`, `strict_torch_determinism=True` (`torch.use_deterministic_algorithms(True)`, `cudnn.deterministic=True`, `cudnn.benchmark=False`), `HF_HUB_OFFLINE=1`, `HF_DATASETS_OFFLINE=1`.

---

## 2. Pinned Dataset Provenance (One-Time Download → Offline Freeze)

- **Dataset / Split:** `HuggingFaceH4/ultrachat_200k` (`train_sft` only; no Alpaca, no old smoke cache, no private interactions)
- **Pinned Revision → Full Resolved Commit SHA:** `8049631` → `8049631c405ae6576f93f445c6b8166f76f5505a`
- **Staged Local Shards Manifest:** `/home/google/symon-lab/repro-36k/shards_manifest.json` (`SHA-256: 1069b51c29047e310d0e6d815988fc3fa52ca1d5930999d19daeb6049a85c202`):
  1. `train_sft-00000-of-00003-a3ecf92756993583.parquet` — `243,999,189` bytes — `afa8fa7426081b2a0e732fb50dbb5cd402a28ad5f0dbe66c0d996d63e7220727`
  2. `train_sft-00001-of-00003-0a1804bcb6ae68c6.parquet` — `243,897,199` bytes — `c8230190bc8b29084c974ff32f05589b458fad1908fc4b2fb2b9e1e9f7921f03`
  3. `train_sft-00002-of-00003-ee46ed25cfae92c6.parquet` — `244,131,731` bytes — `6fe7d2a5e95cf660f972ecaf304aa5632d7f53384e4b0e0d0f44d9c96733c03e`
- **Frozen Tokenized Split (offline via `--shards-manifest`):**
  - Path: `/home/google/symon-lab/repro-36k/ultrachat.json` (`16 MiB`)
  - SHA-256: `acf2ef6ff788b7f7ed3d652288307891d9c4e2971b9b5e54c41a0c2df551998d`
  - Split Verified: `train=1889`, `val=111` (`2,000` unique tokenized rows; zero prompt-group overlap across train/val)

---

## 3. Pre-Run CPU Fixture Test Result

- Command: `CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 /home/google/SymonStack/.venv/bin/python -m unittest discover -s /home/google/SymonStack-reconcile-20261208/tests -p 'test_repro_sft.py' -v`
- Result: **`Ran 4 tests in 1.188s — OK`** (verified offline fixed-order shard freeze determinism, tampered shard hash/size refusal, wrong manifest revision refusal, and bad data hash / bad checkpoint hash / train-val overlap refusal).

---

## 4. Paired 100-Step Baseline Runs (Both Strictly Offline)

| Field | Baseline A | Baseline B |
| :--- | :--- | :--- |
| **Run Directory** | `/home/google/symon-lab/repro-36k/baseline-a` | `/home/google/symon-lab/repro-36k/baseline-b` |
| **Manifest** | `/home/google/symon-lab/repro-36k/baseline-a/manifest.json` | `/home/google/symon-lab/repro-36k/baseline-b/manifest.json` |
| **Result** | `/home/google/symon-lab/repro-36k/baseline-a/result.json` | `/home/google/symon-lab/repro-36k/baseline-b/result.json` |
| **Live Log** | `/home/google/symon-lab/repro-36k/baseline-a/training.log` | `/home/google/symon-lab/repro-36k/baseline-b/training.log` |
| **Status / Final Step** | `complete` / `100` (`2m28s`) | `complete` / `100` (`2m25s`) |
| **Tokens Seen** | `1,415,381` | `1,415,381` |
| **Peak Alloc / Reserved VRAM** | `7.60 / 8.66 GB` | `7.60 / 8.66 GB` |
| **`best_val_loss` (step 100)** | `1.7091` (`ppl 5.52`) | `1.7091` (`ppl 5.52`) |
| **`best.pt` SHA-256** | `212a142421f408a1b9ff84141b0da0d0fc1f3d60e3ccf978e5f6a542fec508fd` | `212a142421f408a1b9ff84141b0da0d0fc1f3d60e3ccf978e5f6a542fec508fd` |
| **`latest.pt` SHA-256** | `68e56fce891b2c14b7a55fd10f88b70af81a0387a0ab42d60b9105bc8ff9fab3` | `68e56fce891b2c14b7a55fd10f88b70af81a0387a0ab42d60b9105bc8ff9fab3` |

---

## 5. Measured Tensor, Metric & Sample Comparison (Baseline A vs. Baseline B)

- **`best.pt` (`torch.bfloat16`, step 100):** `267/267` tensors exact; `373,608,448 / 373,608,448` elements (`100.000000%`, includes tied `lm_head.weight`); `max_abs_diff = 0.0`, `mean_abs_diff = 0.0`, `rms_diff = 0.0`; checkpoint file SHA-256 identical.
- **`latest.pt` (`torch.float32`, step 100):** `267/267` model tensors exact (`373,608,448 / 373,608,448`, `max_abs_diff = 0.0`) AND `798/798` AdamW optimizer state tensors exact; checkpoint file SHA-256 identical.
- **Logged Train Loss Trajectory:** `21/21` logged steps identical (`step 1: 2.312` → `step 25: 1.786` → `step 50: 1.768` → `step 75: 1.801` → `step 100: 1.676`).
- **Validation Metrics (all 4 evals identical):**
  - Step 25: `val_loss = 1.8784` (`ppl 6.54`, `0.35M tok`)
  - Step 50: `val_loss = 1.8133` (`ppl 6.13`, `0.71M tok`)
  - Step 75: `val_loss = 1.8542` (`ppl 6.39`, `1.06M tok`)
  - Step 100: `val_loss = 1.7091` (`ppl 5.52`, `1.42M tok`)
- **Fixed-Prompt `[SAMPLE]` Responses:** `12/12` logged sample responses identical character-for-character across A and B. *(Quality note: 100 steps on 1,889 rows proves pipeline repeatability and drops `val_loss` cleanly to `1.7091`, while sample answers at step 100 are still early/noisy — as expected for a 100-step baseline, not a serving candidate.)*

---

## 6. Non-Modification Verification

- No push, no remote merge, no deploy, no service restart, no model unload, no GGUF export, no longer run.
- Live checkout `/home/google/SymonStack`, running services, serving model, and FineWeb 36k `best.pt` (`aa7df6d5...`) verified unchanged.
