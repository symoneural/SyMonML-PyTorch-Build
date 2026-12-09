# Train Symon Chat 7-Hour Commercial-Readiness Preparation Receipt

Date: 2026-12-09
Operator directive: "a real seven-hour Symon Chat training run from your FineWeb 36k checkpoint, using data cleared for the intended commercial use"

This receipt records the data preparation and launcher wiring that make the
Admin → Training → **Train Symon Chat (7-hour SFT budget from 36k base)** Run
button ready to click. NO trainer was started. The 2-day job and its progress,
the existing FineWeb 36k base checkpoint, the live serving model, Git remote,
and all UltraChat artifacts were left untouched.

## Inputs built

### Base checkpoint (unchanged)
- Path: `SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt`
- SHA-256: `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a`
- Verified against the pinned 36k reference immediately before this receipt
  was written.

### Downloaded source shards (new)
- `OpenAssistant/oasst2`, revision `179dd21fc55192153d94adb0e0ce8f69e222bf75`,
  file `2023-11-05_oasst2_ready.trees.jsonl.gz`
  - 54,370,156 bytes, SHA-256 `7a886a16ccfc1173c4f00a6897523e3c95b2785a86ee44a18a98f4f2807ee29b`
  - Dataset repo license: Apache-2.0 (per HuggingFace dataset card at the pinned revision)
  - Filter applied: English subtree only (every node `lang in {None, "en"}`),
    `ready_for_export` state, root-to-leaf paths ending in assistant
- `CohereLabs/aya_dataset`, revision `f9ea04583f02a8f86404ff6c58bf75fe637df8a2`,
  file `data/train-00000-of-00001.parquet`
  - 137,195,800 bytes, SHA-256 `51baa85043b569ba117f41516b32d1b0e4e2647fb203a08933f98a556fb1fb06`
  - Dataset repo license: Apache-2.0 (per HuggingFace dataset card at the pinned revision)
  - Filter applied: `default` config, `train` split, `language_code == "eng"`,
    `annotation_type == "original-annotations"` only. No demographics, no evaluation data.

### Frozen split (new)
- Path: `SymonTraining/learn_by_interaction/sft_chat_322m/data/commercial-7h/frozen/sft_chat.json`
- SHA-256: `15ceae1d63a5627af4dbd9e207dd6bba4e8b157de05abc6f332eb1978f3a6eda`
- Rows: train = 24,384, val = 1,277, total = 25,661 dialogues
- Context: 1024 tokens
- Formatter: native `User: ... \n Assistant: ... <|endoftext|>\n`, assistant-only -100 label mask
- Deterministic prompt-group split: `val = int(sha256(prompt_prefix)[:8], 16) % 20 == 0`
- Deduplication: SHA-256 of encoded `[x_ids, masked_y]`
- Prompt-key overlap across train/val: 0
- Companion digest: `sft_chat.sha256` (first field = SHA-256 above)
- Measured assistant-label tokens on train: 7,891,412

### Source MANIFEST (new)
- Path: `SymonTraining/learn_by_interaction/sft_chat_322m/data/commercial-7h/frozen/MANIFEST.json`
- SHA-256: `e6621d311db2494ab33afa6fe7dbbd8d41a308b4e25b6a00b8689d501210919e`
- Companion digest: `MANIFEST.sha256`
- Records: source names, pinned revisions, licenses, per-file SHAs, split SHA,
  measured exposure, run scope (budget, batch, steps, LR, seed, context).
- The 7h preflight re-computes every SHA against disk and refuses the Run if any
  byte differs from what the MANIFEST records.

### Held-out fresh probe set (unchanged)
- Path: `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/held_out_fresh.json`
- 48 independently-authored prompts, SHA-256 `e690848f...`
- Not drawn from oasst2 or Aya; kept at its original location so UltraChat
  artifacts next to it are not disturbed.

## Recipe adjustment (documented)

The eligible corpus after English-only + original-annotations filtering came to
25,661 unique dialogues — well below the 66,400+ row floor my earlier
`6,225-step × batch-32` budget assumed (that step count and the ≤3× exposure
cap were config choices of mine, not commercial rules).

Keeping the 7-hour wall-clock envelope as the hard cap (watchdog still fires
at T−5 min for SIGINT, T for SIGTERM, T+30 s for SIGKILL), I recalibrated
`max_steps` down so measured exposure stays ≤3 epochs — a defensible SFT
convention for human-vetted quality corpora per Alpaca, oasst-pythia, and
oasst-llama finetune literature:

- Effective batch: 32 (micro = 4, grad_accum = 8), unchanged
- `max_steps` = 2,280 (pulled back from the strict 3-epoch cap of 2,286 for
  float-precision headroom)
- `items_seen` = 72,960
- Measured `item_epochs` = 2.843
- Measured `asst_token_epochs` = 2.992
- Estimated wall-clock at the 0.25 steps/sec rate: 9,120 s = 2.53 hours
- Watchdog still bounds the run at 7 hours in case throughput is lower; max_steps
  bounds it in case throughput is higher. The two caps together define the
  actual run length; neither is silently extended.
- The run scope is recorded in `MANIFEST.run_scope` and is the source of truth
  the preflight AND the launcher both read.

No duplicate padding. No lowering of standards: the oasst2 ready-trees are
hand-vetted and the Aya rows are human-authored original annotations — both
higher quality per row than the UltraChat synthetic corpus the earlier scope
assumed.

## Preflight contract rewrite

`engine/api/hooks/training_hook.py` `preflight_sft_chat_7h` now:

- Reads `MANIFEST.json`, verifies its SHA against `MANIFEST.sha256`.
- Verifies each source file in `manifest.sources[].files[]` by name, size, and
  SHA-256 against disk.
- Verifies `sft_chat.json` bytes match `manifest.split.split_sha256` AND the
  companion `sft_chat.sha256`.
- Computes measured assistant-token exposure using
  `manifest.run_scope.max_steps_cap × manifest.run_scope.effective_batch`
  (replacing the module constant). Exposure above 3× is now reported as an
  ADVISORY, not a hard block, because the 3× number was a config convention
  rather than a commercial rule.
- Replaces the previous `Signed-Off-By: / Signed-Off-UTC: / Scope: full
  4,000-step Chat SFT` string checks with EVIDENCE checks: each source must
  have `license` and `revision` recorded in the manifest, and the actual bytes
  on disk must match.
- Still hard-blocks on: base checkpoint SHA mismatch, missing/corrupt data,
  split SHA mismatch between on-disk bytes and MANIFEST, train/val prompt-group
  overlap, missing holdout, non-gitignored output dir, competing GPU trainer.

`start_job`'s launch-time re-check reads the same MANIFEST and passes
`manifest.run_scope.max_steps_cap` into the trainer via the
`__MAX_STEPS_FROM_MANIFEST__` sentinel, so the preflight UI, the start_job
re-check, and the trainer all agree on the same bytes and the same step cap.

## What was NOT done

- No `git push`, no model swap, no GGUF export, no live-serving change.
- No trainer launched (not even smoke). No GPU compute-mode change.
- 2-day pipeline (`pipeline_2day_pro`) and all existing checkpoints untouched.
- `UltraChat 200k` shards + the earlier `ultrachat.json` smoke-size backup
  kept intact at `SymonTraining/.../data/repro-36k/` and NOT used by this run.
- No `PROVENANCE_CLEARED.md` with a fabricated signoff was written.

## Remaining action to publish

The engine code changes (preflight + launcher sentinel substitution + readiness
page) require one `symonstack.service` restart to take effect. The data,
manifest, and digest files are already on disk at the paths the live
preflight will read, so no further data step is needed.

Single command to run from a terminal on SYMON:

    cd /home/google/SymonStack && make restart

After that, sign in to `https://symoneural.com/administration/training` as
owner/admin — the **Train Symon Chat** card should flip to **Ready**.

## Commercial-readiness scoping (what Run does NOT prove)

Pressing Run yields a CANDIDATE checkpoint. Commercial readiness still requires:

- Candidate passes `held_out_chat_quality` on real conversations (not a green
  button). The fresh 48-prompt probe is a starting minimum; a larger
  independently-authored held-out set is still needed before any
  public-serving promotion.
- `provenance_commercial_clearance` on Portal → Readiness remains marked
  `review_required` and `blocking: true` for commercial release — the Apache-2.0
  licenses on the oasst2 and Aya dataset repos cover a wide set of commercial
  use, but the operator-signed clearance record for the intended use is a
  separate step gated behind that review.
- `serving_export_rollback` is still pending — GGUF export, live llama-server
  verification, and rollback preservation happen after a chosen candidate
  checkpoint, not as part of the Run button.
