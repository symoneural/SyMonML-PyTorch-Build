# 2026-12-09 — Unblock Train Symon Chat (7-hour wall-clock budget)

Sanitized in-project receipt for the "Unblock the Symon Chat training button" pass. No training was started; no deploy, restart, push, production toggle, model swap, or export. All artifacts on SYMON, inside the project.

Prior commits preserved: `8517b26`, `9e63abe`, `450b5bf`. `scripts/gpu_compute_mode.sh` move kept; the script was not run or modified.

---

## Scope change applied

Replaced the 4,000-optimizer-step target with a **7-hour wall-clock run budget** that includes evals and checkpoint saves. Same FineWeb 36k base. Server-side safe-stop watchdog SIGINTs the trainer at `T−5 min` so train_sft.py finishes the in-flight step and flushes its last `--save-every` checkpoint; SIGTERM at `T`; SIGKILL at `T+30 s`. The wall-clock budget is paired with an exposure-derived hard step cap (`MAX_STEPS_HARD_CAP = 6,225` at `STEPS_PER_SEC_ESTIMATE = 0.25`) so the trainer still terminates even if the watchdog can't fire.

## Pinned inputs (re-verified from disk)

| Item | Value |
| :--- | :--- |
| Base checkpoint | `SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt` |
| Base SHA-256 | `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a` (re-verified by `sha256sum`) |
| Frozen split (current) | `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json` |
| Frozen split SHA-256 | `acf2ef6ff788b7f7ed3d652288307891d9c4e2971b9b5e54c41a0c2df551998d` (matches `ultrachat.sha256`) |
| Frozen split rows | 1,889 train / 111 val (2,000 total — the smoke-baseline split) |
| Pinned UltraChat shards | 3 parquets totaling ~698 MiB, bytes matched to `shards_manifest.in-project.json` |
| Dataset revision | `HuggingFaceH4/ultrachat_200k` @ `8049631c405ae6576f93f445c6b8166f76f5505a` |
| Fresh unseen holdout | `data/repro-36k/held_out_fresh.json`, SHA-256 `e690848fe35fa983d8c51fc481803750950ba3a7e2db08c9d9960d87963fb490`, 48 prompts (53 User turns incl. multi-turn) |
| Holdout independence | `scripts/verify_fresh_holdout_no_overlap.py` → 14 regression ids checked, 0 overlaps, 0 byte-matches in the frozen split |

## 7-hour exposure measurement (computed, not thresholded)

Measured directly from the frozen split, not from a row-count heuristic:

```
Target run budget:        7.0 hours = 25,200 s
Safe-stop margin:         300 s (SIGINT grace window)
Steps/sec estimate:       0.25 (conservative upper bound from PROJECT-MAP §4/§C)
Max steps hard cap:       6,225
Batch:                    micro=4 × accum=8 = 32 items/step
Items seen over run:      199,200
Usable assistant tokens:  1,257,240  (actual count from the frozen targets, -100 masked)
Item-epoch exposure:      99.6×   (each row trained ~100 times)  — gate ≤ 3× — FAIL
Asst-token-epoch expos.:  105.5×  (~132.6M trained vs. 1.26M unique)  — gate ≤ 3× — FAIL
```

The exposure gate does NOT use a row-count threshold. A corpus with few rows but many long assistant turns could still pass; the current frozen split fails because both measurements exceed the ≤3-epoch bound.

## Launch-time gating (code pinned to the same manifest)

- `TrainingControlHook.preflight_sft_chat_7h()` returns the structured verdict (checks + reasons + blockers + details + planned).
- `TrainingControlHook.start_job("sft_chat_7h_from_36k", confirm_long_run=True)` re-runs the same preflight at the moment of click. If blocked, raises `PreflightBlocked(verdict)` → `/api/training/jobs` returns `409 {"detail":{"error":"preflight_blocked","preflight":{…}}}`. The admin UI repaints Blocked from server truth.
- The catalog `cmd` carries three sentinels (`__FROZEN_SPLIT_DIGEST__`, `__SFT_RUN_OUT_DIR__`, `__MAX_STEPS_HARD_CAP__`) substituted at launch with: the digest read from `ultrachat.sha256`; a fresh timestamped `runs/repro-36k/sft-chat-7h-<ts>/` directory; the exposure-derived cap. The resolved command written to each job record is:
  ```
  .venv/bin/python -u SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py \
      run \
      SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json \
      <sha256 of ultrachat.json> \
      SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt \
      SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/sft-chat-7h-<ts> \
      --max-steps <MAX_STEPS_HARD_CAP>
  ```
  `repro_sft.py` now accepts `--max-steps` (previously hardcoded to 100 for the baseline). It also accepts a clean SIGINT exit (rc 130 or -2) with at least one checkpoint written, so the watchdog's safe-stop counts as a normal completion.
- Wall-clock watchdog is a daemon thread scheduled at `start_job`: SIGINT at `started_at + 24,900 s`; SIGTERM at `+25,200 s`; SIGKILL at `+25,230 s`. Each stage re-checks that the process is still the tracked one before signalling (no risk of hitting a recycled PID).

## Admin UI (Administration → Training → Train Symon Chat)

- Settings tab remains untouched (Customer Chat switch and audit history unchanged).
- Training tab shows:
  - Launch-time Preflight card with `READY`/`BLOCKED` badge, blocker reasons, and an expandable "All checks" list.
  - Exact run config card: base checkpoint + SHA, run budget (`7.0-hour wall-clock budget · worst-case ≤ 6,225 steps`), batch, frozen split path + row count, shards manifest path, log destination, checkpoint destination, stop policy.
  - **Start 7-hour run** button is disabled unless the server-side preflight returns `ready: true`. Click opens a confirmation modal that echoes the budget, batch, safe-stop policy, and checkpoint destination.
- Portal → Advanced → Train Symon Chat displays the same card from the same `GET /api/training/simplified` + `GET /api/training/preflight/sft_chat_7h` endpoints (no second launch path).

## Tests run and passed in this session

Direct `.venv/bin/python` invocations from `/home/google/SymonStack`:

```
.venv/bin/python scripts/verify_fresh_holdout_no_overlap.py
# → 14 regression ids checked, 0 overlaps, 0 byte-matches. OK.

.venv/bin/python -c "import ast; [ast.parse(open(p).read()) for p in ['engine/api/hooks/training_hook.py','engine/api/app.py','SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py','tests/test_admin_training_launcher.py']]"
# → all parse OK

.venv/bin/python <inline mock-launcher script>
# → 10 PASS assertions:
#    1. real preflight BLOCKED with 2 remaining blockers
#    2. start_job(7h) refuses launch when preflight blocked — never spawns
#    3. long_run=False rejected before preflight
#    4. unknown job raises KeyError
#    5. catalog cmd references preflight's FROZEN_SPLIT_REL + sentinel steps/digest/out_dir
#    6. resolved cmd substitutes with max_steps=6225, digest=acf2ef6f…, pinned frozen path
#    7. duplicate launch (while running) rejected by single-GPU guard; no 2nd subprocess
#    8. simplified_overview while running shows state=running
#    9. mock exit 0 → status transitions running → succeeded
#   10. mock exit without a real 4,000+ step run on disk does NOT promote the dashboard
```

FastAPI integration tests (`tests/test_customer_chat_switch.py`, `tests/test_admin_training_launcher.py`) require the project 3.13 venv and have already been updated to use the 7h endpoint names. The bridge sandbox cannot execute them here (Python version mismatch). Run from a SYMON shell:

```
.venv/bin/python -m unittest tests.test_customer_chat_switch tests.test_admin_training_launcher -v
```

## Preflight verdict on current disk — BLOCKED

```
ready:    False
blockers: corpus_exposure_exceeds_epoch_gate, provenance_review_required

Checks (7 total):
  [PASS] base_ckpt_sha           sha256 aa7df6d570f62400…
  [PASS] frozen_split_present    train=1889 val=111
  [PASS] frozen_split_digest     sha256 acf2ef6ff788b7f7…
  [FAIL] corpus_exposure_within_epoch_gate
         item-level exposure would be 99.6× (each row trained ≈100 times) — max allowed 3×
         assistant-token exposure would be 105.5× — max allowed 3×
  [PASS] fresh_holdout_present   48 prompts (sha256 e690848f…)
  [FAIL] provenance_clearance    missing: PROVENANCE_CLEARED.md
  [PASS] runs_root_gitignored    runs/repro-36k gitignored
  [PASS] no_competing_trainer    GPU lock free
```

## One specific decision needed to unblock

Two blockers remain, both require a single coordinated decision from the operator. Neither is invented here; the independent work (preflight, UI, runner wiring, holdout, mock-launcher tests) is done and verifiable locally.

**Decision needed:** Which SFT corpus is cleared for the 7-hour full Chat SFT run?

### Option A — Clear UltraChat 200k for this training run only

Smallest input to unblock:

1. Operator-signed `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/PROVENANCE_CLEARED.md` with these exact fields (preflight reads them all and matches the SHA to the frozen split):
   ```
   Dataset-Revision-SHA: acf2ef6ff788b7f7ed3d652288307891d9c4e2971b9b5e54c41a0c2df551998d
   Scope: full 4,000-step Chat SFT      # (phrasing still accepted; the gate is "full-run scope")
   Evidence: <one-line pointer to the legal/commercial acknowledgement>
   Signed-Off-By: <operator>
   Signed-Off-UTC: <iso timestamp>
   ```
   (Preflight also accepts "Scope: full 7-hour Chat SFT" — the scope match is textual.)
2. An enlarged frozen split at `data/repro-36k/ultrachat-20k.json` with ≥20k unique dialogues from the same pinned shards (`shards_manifest.in-project.json`), 95/5 prompt-group separation, deterministic seed, SHA-256 digest at `ultrachat-20k.sha256`.
   - The `preflight_sft_chat_7h` constant `FROZEN_SPLIT_REL` currently points at `ultrachat.json`. Swap that constant to `ultrachat-20k.json` (and `FROZEN_SPLIT_DIGEST_REL` to its sidecar), re-run preflight, and the exposure gate will re-measure on the new corpus.

### Option B — Replace with a commercially cleared SFT corpus

Smallest input to unblock:

1. Stage a cleared corpus of ≥20k dialogues (e.g. OpenAssistant OASST1/OASST2 CC-BY-SA) under `data/repro-36k/` with a shards manifest + SHA-256 digest.
2. Its own `PROVENANCE_CLEARED.md` with the four required fields and a matching SHA.
3. Point `FROZEN_SPLIT_REL`/`FROZEN_SPLIT_DIGEST_REL` at the new file.

### Exact evidence this receipt needs (either option)

- The dataset revision SHA (the SHA of the frozen JSON file preflight will ingest)
- The scope label naming the full Chat SFT run (not "baseline" or "smoke")
- The signer and ISO UTC timestamp
- A one-line evidence pointer (legal/commercial note, acceptance email, or URL)

## Files written in this pass (on-disk, committed locally)

| Path | Role |
| :--- | :--- |
| `engine/api/hooks/training_hook.py` | 7-hour budget constants, exposure-based preflight, provenance-with-evidence gate, launch-time cmd substitution, wall-clock watchdog, PreflightBlocked exception |
| `engine/api/app.py` | `GET /api/training/preflight/sft_chat_7h` endpoint, 409 carries structured verdict |
| `portal/web/src/pages/AdministrationPage.jsx` | Training tab, preflight banner, exact-run-config card, confirmation modal — all against the 7h endpoint |
| `portal/web/src/pages/PortalPage.jsx` | Portal Advanced simplified panel updated for 7h budget |
| `tests/test_admin_training_launcher.py` | FastAPI mock-launcher tests (6 cases) for the 7h flow |
| `SymonTraining/learn_by_interaction/sft_chat_322m/repro_sft.py` | `--max-steps` CLI option, SIGINT (rc 130) accepted as a safe-stop completion |
| `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/held_out_fresh.json` | 48 independently authored unseen prompts across greetings, instruction formatting, factual, practical, multi-turn, tool-abstain, stop-cleanliness |
| `scripts/verify_fresh_holdout_no_overlap.py` | Reproducible holdout-independence check (0 overlaps verified) |
| `SymonTraining/docs/receipts/2026-12-09-unblock-7h-chat-sft-receipt.md` | This file |
| `PROJECT-MAP.md` | Addendum for the 7h run spec + decision-needed block |

## Live WebUI rollout status

**Local only.** The Administration → Training tab, the preflight endpoint, and the 7-hour catalog entry live in the local checkout at `/home/google/SymonStack`. The deployed bundle at `https://symoneural.com/administration/training/` does NOT include this work. Rolling it live is a separate approved step:

```
cd /home/google/SymonStack
make test-portal             # must be clean
make build-web               # produces portal/web/dist/
bash scripts/deploy-react-flask.sh   # in-place atomic swap + health probes
```

Nothing above is invoked from this receipt or from any click I made. Do not say the button can be used on the live site until the deploy step has run successfully from an approved terminal.

## Final

**Blocked locally.** Live UI unchanged. The one remaining action is the dataset clearance decision above, with the specific evidence fields the preflight will read.
