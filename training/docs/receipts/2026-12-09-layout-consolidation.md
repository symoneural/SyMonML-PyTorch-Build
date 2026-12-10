# SymonStack Layout Consolidation Receipt — 2026-12-09

## 1. Existing Project Categories Preserved (Zero New Top-Level Folders)

Derived directly from `/home/google/SymonStack`, `README.md`, `PORTS.md`, launchers, and Git history:

- **Project Root (`/`):** `PROJECT-MAP.md` (procedures front door, renamed from `START-HERE.md`), `README.md`, `PORTS.md`, `Makefile`, `requirements.txt`, `.gitignore`, `SymonStack.code-workspace`. *(Root cleanup: moved `ports.sh` -> `scripts/ports.sh`, `start_stack.sh` -> `scripts/start_stack.sh`, `verify_stack.py` -> `tests/verify_stack.py`, and removed superseded Dec 7 `STACK_HANDOFF.md`.)*
- **`SymonTraining/`:** Five standalone training/export scopes (`learn_by_bin/`, `learn_by_docs/`, `learn_by_code/`, `learn_by_interaction/`, `deploy/`) + `docs/` + `sync_artifacts.sh` + `test_all.py`.
- **`engine/`:** Headless servers (`engine/api/` `:9100`, `engine/cpp/` `:9200`, `engine/storage/` `:9000`/`:9001`).
- **`bridges/`:** MCP bridge (`bridges/symon-mcp/` `:9300` HTTP/SSE + stdio).
- **`portal/`:** Web UI & reverse proxy (`portal/flask_app.py`, `portal/web/`, `portal/index.html`, fallback `portal/server.py`, `:8000`).
- **`scripts/`:** Deploy, rollback, and preflight scripts (`scripts/deploy-react-flask.sh`, `rollback-react-flask.sh`, `test-preflight.sh`, `lib/preflight.sh`).
- **`systemd/`:** User service unit & drop-in template (`systemd/symonstack.service`, `systemd/symonstack.service.d/react-flask.conf.template`).
- **`tests/`:** Automated unit and integration tests (`tests/test_*.py`, `tests/run_graphite_checks.sh`).

---

## 2. Destination Map (Logged Before Moving Files)

| Source Path | Destination Inside `/home/google/SymonStack` | Existing Category | Action | Git Tracking | Notes / Renames |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/home/google/SymonStack-reconcile-20261208/SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py` | `SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py` | `SymonTraining/learn_by_interaction/sft_chat_322m/` | Copy (worktree kept intact) | Tracked | Same filename; verified at commit `8e9bbde` |
| `/home/google/SymonStack-reconcile-20261208/SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md` | `SymonTraining/learn_by_interaction/sft_chat_322m/REPRO_SFT.md` | `SymonTraining/learn_by_interaction/sft_chat_322m/` | Copy | Tracked | Same filename |
| `/home/google/SymonStack-reconcile-20261208/tests/test_repro_sft.py` | `tests/test_repro_sft.py` | `tests/` | Copy | Tracked | Same filename |
| `/home/google/SymonStack-reconcile-20261208/docs/reconciliation/{2026-12-08-reconciliation.md,2026-12-08-test-receipt.md,2026-12-09-sft-baseline-receipt.md}` | `SymonTraining/docs/receipts/{2026-12-08-reconciliation.md,2026-12-08-test-receipt.md,2026-12-09-sft-baseline-receipt.md}` | `SymonTraining/docs/` | Copy into existing docs category (avoids inventing new top-level `docs/`) | Tracked | Same filenames; relocated under existing `SymonTraining/docs/receipts/` |
| `/home/google/symon-lab/repro-36k/{shards,shards_manifest.json,ultrachat.json,ultrachat.sha256}` | `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/{shards,shards_manifest.json,ultrachat.json,ultrachat.sha256}` | `SymonTraining/learn_by_interaction/sft_chat_322m/data/` | Move (atomic same-FS `mv`) | Ignored (existing `sft_chat_322m/data/` + `*.parquet`) | Preserves older `sft_cache.pt` untouched beside it; zero overwrites |
| `/home/google/symon-lab/repro-36k/{baseline-a,baseline-b}` | `SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/{baseline-a,baseline-b}` | `SymonTraining/learn_by_interaction/sft_chat_322m/runs/` | Move (atomic same-FS `mv`) | Ignored (existing `sft_chat_322m/runs/` + `*.pt`) | Keeps A & B separate (never flattened) and leaves older Dec 7 smoke `sft_chat_322m/checkpoints/` untouched |
| *(new)* | `PROJECT-MAP.md` | Project Root | Create (renamed from `START-HERE.md`) | Tracked | Front door index with verified relative links |
| *(new)* | `SymonTraining/docs/FILE-INVENTORY.md` | `SymonTraining/docs/` | Create | Tracked | Per-category file inventory |
| `ports.sh`, `start_stack.sh` | `scripts/ports.sh`, `scripts/start_stack.sh` | `scripts/` | `git mv` | Tracked | Root cleanup: consolidated all stack/ops scripts in `scripts/` (updated `STACK_ROOT`, `Makefile`, `systemd/symonstack.service`, and preflight checks) |
| `verify_stack.py` | `tests/verify_stack.py` | `tests/` | `git mv` | Tracked | Root cleanup: consolidated all test suites in `tests/` (updated `STACK_ROOT` and `Makefile`) |
| `STACK_HANDOFF.md` | *(removed)* | Project Root | `git rm` | Removed | Obsolete Dec 7 snapshot superseded by `README.md`, `PROJECT-MAP.md`, and `PORTS.md` (preserved in Git history) |
| *(new)* | `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/{shards_manifest.in-project.json,RELOCATED-PATHS.json}` | `SymonTraining/learn_by_interaction/sft_chat_322m/data/` | Create sidecars | Ignored (existing `sft_chat_322m/data/`) | Preserves historical `shards_manifest.json` (`1069b51c...`) byte-for-byte while providing a verified offline in-project runnable manifest + relocation record |
| *(narrow `.gitignore` update)* | `.gitignore` & `SymonTraining/.gitignore` | Root / `SymonTraining/` | Patch | Tracked | Add narrow rules: `*.parquet`, `*.env`, and `*.pt.prev` in `SymonTraining/.gitignore` |

*Rename/move log: `START-HERE.md` -> `PROJECT-MAP.md` (Garrett's request); `ports.sh` -> `scripts/ports.sh`, `start_stack.sh` -> `scripts/start_stack.sh`, `verify_stack.py` -> `tests/verify_stack.py`, `symonstack.service` -> `systemd/symonstack.service`; removed obsolete `STACK_HANDOFF.md`. No conflicting versions were flattened; no files were moved to Google Drive or wrapped in an archive.*

---

## 3. Project-Owned Exceptions Remaining Outside `/home/google/SymonStack` (By Design)

| Exact Path | Reason It Stays Outside `/home/google/SymonStack` |
| :--- | :--- |
| `/home/google/SymonStack/engine/cpp/src/llama.cpp/.git` | Gitignored third-party upstream clone (`ggml-org/llama.cpp` @ `8b8662c3707ca0b23bfb8ff69096d34e089e8b3d`) required by `engine/cpp/build_llama_server.sh` and `SymonTraining/deploy/export_hf_and_gguf.py`; **not** a second SymonStack checkout. |
| `/home/google/minio-data` | Live MinIO S3 object-store data directory for `minio.service` (`:9000`/`:9001`, bucket `local/symon-model-training`). |
| `/home/google/.config/symon/stripe.env` & `/home/google/.config/minio/env` | Runtime secrets/credentials (`chmod 600`); intentionally outside Git and never linked or exposed in tracked docs. |
| `/home/google/.config/systemd/user/symonstack.service` *(symlink -> `/home/google/SymonStack/systemd/symonstack.service`)*, `/home/google/.config/systemd/user/symonstack.service.d/react-flask.conf`, `/home/google/.config/systemd/user/minio.service`, `/etc/caddy/Caddyfile` | Required Linux systemd and Caddy host configuration locations. |
| `/home/google/.cache/huggingface/` | Standard HuggingFace library cache directory. |
| `/home/google/SymonModelTraining/` | Legacy pre-unification folder containing only an empty 2-byte `SymonModelTraining.code-workspace` stub (`{}`); superseded by `/home/google/SymonStack/SymonStack.code-workspace`. |
| `/home/google/share/` | Garrett's personal drop folder (private network sheets, live-host notes, prompt markdowns); excluded from Git. |

---

## 4. Verification Status

- **Physical consolidation:** All 3 pinned UltraChat `train_sft` Parquet shards (`698.1 MiB`), `shards_manifest.json` (`1069b51c...`), frozen `ultrachat.json` (`acf2ef6f...`), and paired `baseline-a` & `baseline-b` runs (`best.pt` `212a1424...`, `latest.pt` `68e56fce...`) moved atomically on `/dev/nvme0n1p3` (UUID `8ae3fbb6-4851-4cdf-86da-037671ad2bb6`) into `SymonTraining/learn_by_interaction/sft_chat_322m/{data,runs}/repro-36k/` and verified byte-exact by SHA-256. Empty `/home/google/symon-lab/` removed.
- **Reconciled code, tests & receipts:** `repro_sft.py`, `REPRO_SFT.md`, `tests/test_repro_sft.py`, and all 3 sanitized receipts physically placed in their existing categories (`sft_chat_322m/`, `tests/`, `SymonTraining/docs/receipts/`) with zero new top-level folders.
- **Single canonical checkout & preserved Git provenance:** All changes from `/home/google/SymonStack-reconcile-20261208` (`reconcile/2026-12-08-integration`, including PR #4 `4238e426`, offline shard support `8e9bbde`, and paired baseline receipt `54ba1a6`) plus this layout consolidation, root cleanup, and `PROJECT-MAP.md` runbooks are integrated into one tested local tip on `reconcile/2026-12-08-integration`, fast-forwarded onto local `main` in `/home/google/SymonStack` with **zero live-site runtime file changes**, and the redundant sibling worktree checkout `/home/google/SymonStack-reconcile-20261208` removed while keeping the `reconcile/2026-12-08-integration` branch ref intact in Git (zero history rewrite, zero branch/commit deletion).
- **Front door & inventory:** `PROJECT-MAP.md` (with actionable runbooks A–H and honest reproducibility provenance) and `SymonTraining/docs/FILE-INVENTORY.md` (280 physical files across 11 existing categories) verified with zero broken relative links and zero secret/private-log exposure.
- **Relocated offline manifests:** Historical `shards_manifest.json` (`1069b51c...`), `ultrachat.sha256`, and `baseline-{a,b}/manifest.json` preserved byte-for-byte; `shards_manifest.in-project.json` + `RELOCATED-PATHS.json` verified strictly offline (`HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1`) to reproduce identical `train`/`val` arrays (`1,889` / `111`).
- **Git hygiene:** Narrow `.gitignore` rules (`*.parquet`, `*.env`, `*.pt.prev`, plus existing `sft_chat_322m/{data,checkpoints,runs}/`) confirmed; zero binaries/datasets/secrets appear in `git status`.
- **No push, no cloud upload, no deploy, no service restart, no training, no export.**
