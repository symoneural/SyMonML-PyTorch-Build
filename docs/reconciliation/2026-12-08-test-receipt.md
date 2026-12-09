# SyMoNeuRaL Reconciliation Test Receipt — 2026-12-08

- **Worktree:** `/home/google/SymonStack-reconcile-20261208`
- **Branch:** `reconcile/2026-12-08-integration`
- **Python Environment:** `/home/google/SymonStack/.venv/bin/python` (`Python 3.13.5`)
- **Mode:** Strictly CPU-only (`CUDA_VISIBLE_DEVICES=""`) & disposable `/tmp` fixtures — zero training, zero export, zero model switch, zero live service restart.
- **Verified Input Checkpoint (read-only hash check only):**
  - `/home/google/SymonStack/SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt`
  - SHA-256: `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a` (matches `repro_sft.BASE_SHA`)

---

## 1. PR #4 (`repro_sft.py` & `REPRO_SFT.md`) Guard & Runbook Verification — **9/9 PASS**

Executed from `/home/google/SymonStack-reconcile-20261208` using `CUDA_VISIBLE_DEVICES="" /home/google/SymonStack/.venv/bin/python`:

| # | Check | Result |
| :-: | :--- | :--- |
| 1 | `repro_sft.py verify` accepts valid disjoint 2,000-row frozen JSON fixture (`1900` train / `100` val) | **PASS** (`Verified train=1900 val=100`, exit `0`) |
| 2 | `repro_sft.py verify` refuses wrong data SHA-256 | **PASS** (`ValueError: Frozen data digest mismatch`, exit `1`) |
| 3 | `repro_sft.py run` refuses wrong data SHA-256 before creating output dir | **PASS** (`ValueError: Frozen data or 36k checkpoint digest mismatch`, exit `1`, no dir created) |
| 4 | `repro_sft.py run` refuses bad checkpoint SHA-256 before creating output dir | **PASS** (`ValueError: Frozen data or 36k checkpoint digest mismatch`, exit `1`, no dir created) |
| 5 | `repro_sft.py verify` rejects train/validation prompt-group overlap | **PASS** (`ValueError: Prompt group overlaps across train and validation`, exit `1`) |
| 6 | `repro_sft.py run` rejects train/validation overlap even with valid real 36k checkpoint | **PASS** (`ValueError: Prompt group overlaps across train and validation`, exit `1`, no dir created) |
| 7 | `repro_sft.py run` passes valid data SHA + real 36k checkpoint SHA + clean worktree `git status` on `CODE`, then refuses in-repo output dir (zero GPU/training launched) | **PASS** (`ValueError: Use a new run directory outside the checkout`, exit `1`) |
| 8 | `repro_sft.py freeze` refuses writing frozen dataset inside checkout | **PASS** (`ValueError: Keep frozen token data outside the checkout`, exit `1`) |
| 9 | Runbook module imports (`tiktoken`, `datasets`, `train_sft._format_and_mask_dialogue`), worktree `REPO` path resolution, `BASE_SHA == sha256(live 36k best.pt)`, and assistant-only `-100` masking | **PASS** |

*Runbook note for separate worktrees:* Replace `.venv/bin/python` in `REPRO_SFT.md` with `/home/google/SymonStack/.venv/bin/python` when running from a worktree that does not duplicate `.venv/`.

---

## 2. Repository CPU-Only & Disposable Test Suites — **ALL PASS**

1. **Python Unit Suite (CPU-only):**
   - Command: `CUDA_VISIBLE_DEVICES="" /home/google/SymonStack/.venv/bin/python -m unittest discover -s /home/google/SymonStack-reconcile-20261208/tests -p 'test_*.py'`
   - Result: **`Ran 59 tests in 24.197s — OK`**
2. **Deploy/Rollback Preflight Suite (disposable systemd unit & temp dirs):**
   - Command: `bash /home/google/SymonStack-reconcile-20261208/scripts/test-preflight.sh`
   - Result: **`preflight tests: 20 pass, 0 fail`**
3. **Static Syntax & Zone Isolation Check:**
   - Command: `bash -n` on all 48 shell scripts + Python AST cross-zone import audit across `engine/`, `bridges/`, `portal/`
   - Result: **`[PASS] bash -n (48 scripts) + zero cross-zone Python imports verified in worktree`**

---

## 3. Live Checkout Non-Modification Proof

Live `/home/google/SymonStack` verified unchanged before and after reconciliation:
- `HEAD`: `a555348bd11716771c47f314e23bf85db403e62b` (unchanged)
- `git status --porcelain=v1`: identical 17 dirty/staged/untracked entries with identical SHA-256 digests
- FineWeb 36k checkpoint `best.pt`: identical `747,298,345` bytes and SHA-256 `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a`
- Running services & `symonstack.service` PIDs: never restarted or modified
