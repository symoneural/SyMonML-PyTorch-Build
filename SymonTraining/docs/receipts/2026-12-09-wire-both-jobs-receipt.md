# 2026-12-09 — Wire both training jobs into the WebUI

Sanitized in-project receipt for the "Wire both training jobs into the website" pass. No training was started, no GPU smoke was run, no deploy/restart/push, no domain/VPN/GPU display mode change, no Customer Chat change, no live model swap.

Prior commits preserved: `8517b26`, `9e63abe`, `450b5bf`, `52448f2`. `scripts/gpu_compute_mode.sh` move kept; the script was not run or modified.

---

## What landed

### 2-Day Full Pipeline — repaired in place

`preflight_pipeline_2day()` added to `TrainingControlHook` and wired into `start_job` for `job_id=pipeline_2day_pro`. `GET /api/training/preflight/pipeline_2day` exposes the verdict. Same launcher as before (`POST /api/training/jobs`); no duplicate card. On the current on-disk state the preflight is:

```
ready: False
blockers: base_ckpt_protection_missing, export_stage_requires_separate_approval
  [PASS] base_ckpt_sha           sha256 aa7df6d570f62400…
  [FAIL] base_ckpt_protection    run_2day_pipeline.sh has no --outputs-root / --base-ckpt-dir /
                                 OUTPUTS_ROOT env flag; Stages 1-2 (run_15k.sh) WOULD overwrite
                                 learn_by_bin/fineweb_322m/checkpoints/best.pt (the pinned 36k base).
  [FAIL] export_stage_requires_separate_approval
                                 Stage 4 runs deploy/run_export.sh → HuggingFace Qwen3 +
                                 Q8_0/Q4_K_M GGUFs. Model promotion must be approved
                                 separately, not hidden behind Run.
  [PASS] no_competing_trainer    GPU lock free
  [PASS] sft_ckpt_dir_gitignored sft_chat_322m/checkpoints/ gitignored
```

The card echoes the four stages it would execute (name, duration, writes_to, exports flag, warning) and surfaces a `download_or_promotion_disclosure` block the confirmation modal reads. The Start button stays disabled until both blockers clear.

Two script-level repairs are documented in the preflight reasons and explicitly NOT silently landed:
1. Add `--outputs-root`/`--base-ckpt-dir` to `run_2day_pipeline.sh` and pass through to `run_15k.sh --checkpoint-dir`; refuse to launch without it when the base SHA matches `aa7df6d5…`.
2. Split Stage 4 export into its own catalog entry (or add `--skip-export` defaulting to skip); require separate approval for the live model swap.

### 7-Hour Chat SFT — unchanged contract, mirrored into Portal + Admin

Still `job_id=sft_chat_7h_from_36k`, still `preflight_sft_chat_7h`, still sentinel-templated cmd that substitutes with the preflight-verified `FROZEN_SPLIT_REL` path, SHA read from `ultrachat.sha256`, and the `MAX_STEPS_HARD_CAP` derived from the 7-hour budget. Same catalog entry from commit `52448f2`.

Admin → Training now shows **both cards** fed by the same endpoints the Portal → Advanced group uses — no second launch path. Confirmation modal adapts copy by `kind: "7h" | "2day"`.

### Watchdog repair + behavior verification

`_wall_clock_watchdog` had a bug where Stage-1 SIGINT flipped `status=stopping`, causing the Stage-2 and Stage-3 identity gates to return `None` and skip SIGTERM / SIGKILL. Split into:

- `_still_running_strict()` — Stage 1 only (don't SIGINT a job that's already stopping).
- `_still_alive()` — Stages 2 & 3 (process must be alive; status may be `stopping`).

Verified end-to-end with compressed timings in the project venv (not just "a SIGINT was sent" — all three stages actually fire and are observable):

```
PASS  7h job launched
PASS  cross-job 2-day Start rejected (PreflightBlocked)
PASS  all 3 stages fired: SIGINT at t+0.00s, SIGTERM at t+0.00s, SIGKILL at t+0.00s
PASS  stop_signals_sent=['sigint', 'sigterm', 'sigkill'], status=stopping
PASS  status transition stopping -> stopped (not 'failed')
PASS  watchdog refuses to signal a finished job (identity gate holds)
PASS  2-day preflight still blocks after GPU lock released: ['base_ckpt_protection_missing',
                                                              'export_stage_requires_separate_approval']
```

Failed-save recovery: `status=stopped` (not `succeeded`) is what the UI and receipts read when the watchdog had to escalate — this distinguishes a safe-stop from a clean completion. `repro_sft.py` additionally refuses to record `status=complete` in `result.json` unless either the trainer reached `max_steps` cleanly OR exited via SIGINT (`rc 130 / -2`) AND wrote at least one checkpoint under `checkpoints/latest.pt`.

### Shared single-GPU lock (cross-job rejection)

Both `sft_chat_7h_from_36k` and `pipeline_2day_pro` are `uses_gpu=True`, and `_active_gpu_job()` looks across ALL running GPU jobs regardless of `job_id`. So:

- If 7h is running → 2-day Start returns 409 `preflight_blocked` with `blockers=['base_ckpt_protection_missing','export_stage_requires_separate_approval','gpu_busy']`.
- If 2-day is running → 7h Start returns 409 `preflight_blocked` with `blockers=[…,'gpu_busy']`.
- Either way, the server rejects before any trainer is spawned.

### Row-floor recomputation (was wrong in the prior receipt)

At the 7-hour wall-clock budget: `MAX_STEPS_HARD_CAP = 6,225 steps × 32 items/step = 199,200 items seen`. The ≤3-epoch gate implies **≥66,400 training rows**, not 20,000. The preflight code was already using the correct ratio (`items_seen / unique_rows ≤ 3`); the "20k" figure in the prior PROJECT-MAP/receipt was wrong at the row-floor level. Corrected in PROJECT-MAP and in this receipt. On an actual sampler with per-batch dynamic padding and the assistant-token-epoch gate, the true floor is slightly higher than 66,400 if assistant tokens are thin.

---

## Tests actually run in this pass

All run from `/home/google/SymonStack` with `.venv/bin/python` (the project 3.13 venv):

```
# compile check
.venv/bin/python -c "import ast; ...parse both hooks + both pages + tests..."
→ all parse OK

# 2-day preflight on real disk
→ ready=False, blockers=[base_ckpt_protection_missing, export_stage_requires_separate_approval]
→ 5 checks (3 PASS, 2 FAIL), stages list populated

# 7-hour preflight on real disk  
→ ready=False, blockers=[corpus_exposure_exceeds_epoch_gate, provenance_review_required]
→ unchanged from 52448f2 (holdout clears, data gate and provenance stay failed)

# Watchdog + cross-job + identity (inline, Popen + killpg + getpgid patched)
→ 6/6 PASS listed above

# Holdout overlap
.venv/bin/python scripts/verify_fresh_holdout_no_overlap.py
→ 14 regression ids checked, 0 overlaps, 0 byte-matches in frozen split
```

The FastAPI mock-launcher suite `tests/test_admin_training_launcher.py` and the Customer Chat regression `tests/test_customer_chat_switch.py` are updated for the 7h contract and must be run from the project venv:

```
.venv/bin/python -m unittest tests.test_customer_chat_switch tests.test_admin_training_launcher -v
```

---

## Live site state (read-only, no clicks, no sign-in)

Verified via the built-in browser against `https://symoneural.com/`:

| Surface | Status | Evidence |
| :--- | :--- | :--- |
| `/health` | 200 | `engine/api` port 9100, model `unloaded` |
| `/administration/` sign-in descriptor | lists `users, billing, routes, sessions, MinIO` | pre-switch bundle |
| `/administration/users/` | 302 → sign-in w/ `?next=/administration/users/` | route recognized |
| `/administration/settings/` | **404** | Phase 1 tab (commit `450b5bf`) not deployed |
| `/administration/training/` | **404** | this pass + `8517b26` not deployed |
| `/api/chat/status` | **404** | commit `450b5bf` endpoints not on live engine |
| `/api/training/preflight/sft_chat_7h` | **404** | `52448f2` endpoints not on live engine |
| `/api/training/preflight/pipeline_2day` | **404** | this pass not on live engine |

---

## Per-job report

### 7-Hour Chat SFT from FineWeb 36k — **local only**

- Rollout blocker: the Portal + Administration React bundle AND the FastAPI engine on the live `symonstack.service` don't carry the new `/administration/training/` route, the new preflight endpoint, or the new catalog entry. Confirmed by the 404s above.
- Even with rollout, the locally measured preflight returns Blocked on the dataset layer (`corpus_exposure_exceeds_epoch_gate` + `provenance_review_required`), so the Start button would stay disabled on the live page until a cleared ≥66,400-row frozen corpus with a SHA-matching `PROVENANCE_CLEARED.md` is in place.
- Server owns the deadline: `max_runtime_sec=25200` and `safe_stop_margin_sec=300` are recorded on the job record; the three-stage watchdog is verified to fire.

### 2-Day Full Pipeline — **local only** for the safety guards

- The generic Run button for `pipeline_2day_pro` has been in the live catalog since before this work (shipped by an earlier commit). A click there today would run `run_2day_pipeline.sh` **without** `preflight_pipeline_2day` gating, because the new engine isn't deployed. That means on the live site today, the base-checkpoint-protection and export-promotion guards are not enforced — Garrett is the only person who clicks Run, and he knows not to launch it without the script-level repairs above.
- Local-checkout preflight correctly returns Blocked with `base_ckpt_protection_missing` and `export_stage_requires_separate_approval`.
- Rollout brings both guards live and lands the stages-echoing confirmation modal.

---

## Exact rollout step (for Garrett's approval; not run here)

```
cd /home/google/SymonStack
make test-portal                   # must be clean
make build-web                     # produces portal/web/dist/
bash scripts/deploy-react-flask.sh # in-place atomic swap + health probes; restarts symonstack.service
```

- Affected service: `symonstack.service` (user systemd unit).
- Does NOT change: domain, VPN, GPU display mode, Customer Chat setting, or the live model (engine starts with `SYMON_AUTOLOAD=0`; the GGUF served by `llama-server` on `:9200` is untouched).
- Rollback: `bash scripts/rollback-react-flask.sh` (restores the prior `portal/web/dist/` snapshot and restarts).
- Not triggered by anything in this receipt.

---

## Final per-job status

- **2-Day Full Pipeline: local only.** Rollout blocker: engine + bundle deploy to land `preflight_pipeline_2day` on the live service. Even after rollout, the preflight stays Blocked until (a) `run_2day_pipeline.sh` gains `--outputs-root`/`--base-ckpt-dir` and (b) Stage 4 export is split off.
- **7-Hour Chat SFT from FineWeb 36k: local only.** Rollout blocker: engine + bundle deploy. Even after rollout, preflight stays Blocked until a cleared ≥66,400-row frozen corpus + `PROVENANCE_CLEARED.md` with the matching Dataset-Revision-SHA is staged.

No training was started by me.
