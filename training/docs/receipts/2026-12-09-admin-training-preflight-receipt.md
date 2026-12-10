# 2026-12-09 — Admin Chat Switch, Training Simplification & 4,000-step Chat SFT Preflight Receipt

Sanitized record for the three-part change requested on 2026-12-09:

1. **Admin Customer Chat on/off switch** (Phase 1) — code-complete locally.
2. **Simplified Training section** (Phase 2) — code-complete locally.
3. **Preflight for one full 4,000-step first-party Chat SFT** (Phase 3) — read-only verification complete; the launch itself is blocked here and the reasons are reported below rather than worked around.

No deploy, restart, GitHub push, production toggle, model swap, live payment, or public release in this pass.

---

## Part 1 — Admin Customer Chat on/off switch

### What changed, by file

- `engine/api/hooks/auth_hook.py` — added `settings` and `settings_audit` tables (CREATE IF NOT EXISTS, so existing DBs are upgraded safely), the `SETTING_CUSTOMER_CHAT_ENABLED = "customer_chat_enabled"` key, a seed row (default `"1"` — never overwrites an existing value), and `get_setting / get_bool_setting / list_settings / set_setting / list_settings_audit` methods. `set_setting` normalizes boolean inputs to `"1"/"0"` and writes an audit row on every real change (idempotent saves skip the audit row).
- `engine/api/app.py` —
  - `GET /api/chat/status` (public) returns `{ok, customer_chat_enabled, label, message, switch_scope}` so the chat UI can disable its composer and show a banner.
  - `GET /api/admin/settings` and `PUT /api/admin/settings/customer_chat_enabled` are gated by `require_logged_in_admin` (owner/admin only; 403 otherwise).
  - `/v1/chat/completions` now rejects non-admin callers with HTTP 503 before any inference, tool dispatch, or token debit when the switch is OFF. Owners/admins and valid admin Bearer tokens still bypass it so team quality probes continue.
  - `/api/auth/status` carries `customer_chat_status` so bootstrap pages don't need a second round-trip.
- `portal/web/src/nav/destinations.js` — added a `settings` tab to `ADMIN_TABS`; `/administration` (and `/administration/settings`) now route to the new Settings tab.
- `portal/web/src/pages/AdministrationPage.jsx` — Settings tab with:
  - A labeled **Customer Chat** switch, ON/OFF status, scope label ("Rejects new customer-facing chat generation before inference, tool dispatch, or token debit; an already accepted stream finishes normally"), and an explicit-confirmation modal before either direction.
  - A short recent-changes audit list (key, old → new, when, who, note).
- `portal/web/src/components/ChatComposer.jsx` — accepts `disabled`, `disabledPlaceholder`, `disabledNote`; textarea goes `readOnly`, send & plugins buttons disable, Enter is swallowed, foot status shows "Chat paused".
- `portal/web/src/pages/SymonChatPage.jsx` — fetches `/api/chat/status` on boot and on tab refocus; shows a "Chat is temporarily unavailable" banner for customers when OFF; passes `disabled` to `ChatComposer`; `sendMessage` re-checks the status before dispatching and refuses locally if still OFF.
- `portal/flask_app.py` — adds `/administration/settings` to `MOUNT_PREFIXES`, `PROTECTED_MOUNTS`, and `REACT_MOUNT_FALLBACKS` so the SPA mount serves the new path behind owner/admin login.

### Scope that the switch intentionally does NOT change

- Not touched: sign-in, chat history, administration, training, billing.
- Not touched: production value of the switch. The default seed is `"1"` (ON), and seeding uses `INSERT OR IGNORE` so any running DB keeps its current value.
- Not touched: the serving model, the C++ llama-server, Baseline A/B, or any checkpoint on disk.
- Already-accepted streams continue normally: the check is at request entry, not inside the SSE generator loop.

### Tests added

`tests/test_customer_chat_switch.py` — pytest/unittest style, mirrors the setup pattern used by `tests/test_billing_and_metering.py` and `tests/test_admin_route_protection.py` (per-test temp sqlite, hot-swap of `auth_hook`/`billing_hook`, isolated TestClient, fake upstream llama-server for the re-enable path). It verifies:

| # | Test | Asserts |
| :--- | :--- | :--- |
| 1 | `test_default_customer_chat_is_on_and_advertised` | fresh DB → `customer_chat_enabled: true` in `/api/chat/status` and `/api/auth/status`; label "Customer Chat"; message is `null`. |
| 2 | `test_customer_cannot_change_switch` | customer gets 403 on both `GET /api/admin/settings` and `PUT /api/admin/settings/customer_chat_enabled`; DB value stays ON; no audit row. |
| 3 | `test_admin_can_toggle_switch_with_audit` | admin flips OFF then ON; both audit rows recorded (newest first); a brand-new `AuthAccessHook` reading the same sqlite file reports the same value; saving the same value a second time is idempotent and adds no audit row. |
| 4 | `test_disabled_switch_refuses_customer_chat_with_zero_tokens_touched` | customer POST `/v1/chat/completions` returns 503, wallet balance unchanged, no `chat_usage` ledger entry. |
| 5 | `test_admin_bypasses_switch_while_customers_are_blocked` | with the switch OFF, an admin POST succeeds end-to-end via a fake `/v1/completions` upstream. |
| 6 | `test_reenabling_switch_restores_streaming_and_metering` | round-trip OFF → ON; blocked request stays 503; after re-enable, a customer request succeeds and debits exactly one `chat_usage` entry. |

All six tests are offline, CPU-only, and leave no residue outside tempdirs.

---

## Part 2 — Simplified Training section

### What changed, by file

- `engine/api/hooks/training_hook.py`:
  - Added a new catalog entry `sft_chat_4000_from_36k` that reuses the existing `train_sft.py` runner with `--init-from <fineweb_322m best.pt> --max-steps 4000`. No new launcher script, no duplicate shell wrapper — launches route through the existing `TrainingControlHook.start_job` single-GPU guard, SIGINT atomic save, and long-run confirmation.
  - Added `simplified_overview()` returning exactly three items with real on-disk state:
    1. **FineWeb 36k Base** — completed, with `checkpoint` / `run_summary` / `receipt` paths.
    2. **Train Symon Chat** — recommended next run (4,000 steps from the 36k base). State is derived from:
       - a currently running job with `job_id == "sft_chat_4000_from_36k"` → `running`;
       - any other GPU job holding the lock → `blocked` with reason;
       - otherwise scanned `runs/repro-36k/*/result.json` for one that reports `status: "complete"` **and** whose `manifest.json` records `max_steps ≥ 4000`. A 100-step smoke replay (Baseline A/B, 1,889/111 rows) never satisfies this and never promotes the item to `complete`.
    3. **Larger Symon Base** — `future` step, `runnable: false`, no action button rendered.
- `engine/api/app.py` — added `GET /api/training/simplified` (admin-only) returning the three items.
- `portal/web/src/pages/PortalPage.jsx` — Advanced tab:
  - Replaced the "Advanced Research & Batch Jobs" header with a focused "Training" header and the 3-item panel at the top.
  - The old full catalog (every verify / export / short / long job) now lives inside a `<details>` collapsed by default, labeled "Runbook — every job in the catalog". Planned roadmap tracks remain inside that runbook. Scripts, launchers, checkpoints, and receipts are unchanged on disk.
  - The simplified panel's "Start 4,000-step run" button routes through the existing `handleStartJob(job, false)` → `POST /api/training/jobs` with the long-run confirmation modal already in place.

### What the Training section explicitly does NOT do now

- Tiny Shakespeare, TinyStories, smoke SFT, overnight pipelines, 2-day pipeline, long-context, and sparse MoE entries are present on disk (`SymonTraining/learn_by_docs/tiny_shakespeare/`, `SymonTraining/learn_by_bin/tinystories_322m/`, `.../sft_chat_322m/run_smoke.sh`, etc.) and are still in the catalog/runbook — they do not appear in the default training list.
- No GPT-OSS entry, no fallback to a substitute or hosted model.
- Design Preview look and the mobile Admin tabs are untouched; I only added a Settings tab to `ADMIN_TABS`, which the existing `BottomTabBar` already renders.

---

## Part 3 — Preflight for one full 4,000-step first-party Chat SFT

### Static verification — PASS

| Check | Status | Evidence |
| :--- | :--- | :--- |
| Base checkpoint SHA-256 matches `aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a` | PASS | `sha256sum SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt` → matches. |
| Pinned UltraChat parquet shards present on disk at expected sizes | PASS | `shards/train_sft-0000[0-2]-of-00003-*.parquet` present at 243.99 / 243.90 / 244.13 MB (matches `shards_manifest.in-project.json`). |
| Frozen split hash digest file intact | PASS | `data/repro-36k/ultrachat.sha256` → `acf2ef6ff788b7f7ed3d652288307891d9c4e2971b9b5e54c41a0c2df551998d`. |
| Project-local `runs/` and `data/` directories are gitignored | PASS | `.gitignore` lines 30–32 cover `.../sft_chat_322m/data/`, `.../checkpoints/`, `.../runs/`. `git check-ignore -v` confirms. |
| Assistant-only loss masks prompts and padding | PASS | `train_sft.py` lines 54–82 build a `loss_mask` that is False for System/User prefixes and True only for assistant content; line 94 maps non-assistant positions to `-100`; line 263/471 pass `ignore_index=-100` to `F.cross_entropy`. |
| Native (`User: … \nAssistant: …`) conversation format — not ChatML | PASS | `train_sft.py` line 54 and the `format_symon_prompt` in `engine/api/hooks/chat_guard.py` both use the plain format; `chat_guard.py` explicitly warns that Symon 322M is NOT trained on `<|im_start|>` / `<|im_end|>` ChatML. |
| No competing trainer running at inspection time | PASS | `pgrep -af 'train_(bin|sft)\.py'` returned no matching processes. |

### Static verification — HOLDS on data provenance (not a mechanical failure — a policy call)

The task required "verified provenance and commercial-use terms, plus suitable first-party examples" and "No GPT-OSS, substitute model, external teacher, or hosted training." Against that bar:

- **FineWeb-Edu base and GPT-2 BPE tokenizer** — clear (`ODC-By` and `MIT`, documented in PROJECT-MAP §2).
- **`HuggingFaceH4/ultrachat_200k`** — the project's own PROJECT-MAP lists this as **REVIEW REQUIRED** because its assistant turns are synthesized by the OpenAI API (external teacher). The repo license is MIT, but the content provenance does not cleanly satisfy a "first-party Symon only, no external teacher" instruction.
- **First-party Symon example corpus** — none staged yet. The repo has no `data/` manifest of hand-authored or Symon-captured instruction pairs beyond the 14 regression tasks (`engine/api/app.py` enumerates these in `/api/admin/readiness`'s `held_out_chat_quality` block).

Per the task's explicit instruction — *"If eligible data is insufficient, report the smallest pinned addition needed, without quietly shrinking the run or replaying the smoke set"* — this preflight stops short of launching with the current corpus. See "Smallest pinned addition needed" below.

### Sandbox limitation — cannot launch here

The chat session that is running this change does not have GPU access to the host:

```
$ which nvidia-smi
(not installed)
$ ls /dev/nvidia*
(no such file or directory)
$ .venv/bin/python -c "import torch; print(torch.cuda.is_available())"
ModuleNotFoundError: No module named 'torch'
```

A real 4,000-step Chat SFT run must be launched directly from a shell on SYMON with the project `.venv` on PATH — either as a one-shot CLI (see the launch command below) or via `POST /api/training/jobs` with `job_id=sft_chat_4000_from_36k` once the data blockers above are resolved. The simplified training dashboard renders this job entry with the existing long-run confirmation modal and the single-GPU guard already in place.

### Smallest pinned addition needed (so a full run is honest, not a replay)

The goal of the run is to prove "assistant-masked SFT on a substantially larger set teaches clean stopping, multi-turn recall, and instruction formatting without raw control-tag leaks." The smallest addition that lets us launch honestly:

1. **Data provenance decision (one-line policy)** — either:
   - **(A)** Operator-signed "UltraChat approved for this training run only (not commercial release)" note committed next to `shards_manifest.in-project.json`, acknowledging that UltraChat assistant turns are OpenAI-synthesized and that the resulting checkpoint is treated as an experimental artifact, not a serving candidate for production; OR
   - **(B)** Replace UltraChat with a commercially cleared SFT dataset, e.g. a frozen manifest of OpenAssistant OASST1 / OASST2 CC-BY-SA, Databricks dolly-15k CC-BY-SA, or a hand-authored first-party Symon corpus — staged under `SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/<new>/` with SHA-256 digests.
2. **Enlarged frozen split** — regenerate `data/repro-36k/ultrachat-20k.json` (or `oasst-20k.json` under (B)) with ~20,000 dialogues, 95/5 prompt-group separation, zero initial-prompt overlap, deduplication, and full digest. The existing `repro_sft.py freeze` supports exactly this — only the hard-coded `COUNT = 2000` and `--max-steps 100` need parameterizing (one argument each; no new launcher).
3. **Fresh unseen pass/fail probe set** — add a second small JSON file under `data/repro-36k/held_out_fresh.json` with ~50 prompts none of them in UltraChat or the 14 regression tasks. The existing `/api/admin/readiness.held_out_chat_quality` block already carries the 14-task set, so this just adds a second file read by the comparison pass (not blocking, but required by the task's "lock the existing 14 tasks as regression checks and a fresh unseen pass/fail set" clause).

With items 1–3 in place, the launch command is:

```bash
# From a real SYMON shell, with .venv active and no competing trainer:
cd /home/google/SymonStack
read -r DIGEST _ < SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat-20k.sha256
OUT="SymonTraining/learn_by_interaction/sft_chat_322m/runs/repro-36k/sft-chat-full-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
HF_HUB_OFFLINE=1 HF_DATASETS_OFFLINE=1 \
  .venv/bin/python SymonTraining/learn_by_interaction/sft_chat_322m/train_sft.py \
  --init-from SymonTraining/learn_by_bin/fineweb_322m/checkpoints/best.pt \
  --max-steps 4000 \
  --cache-path "$OUT/sft_cache.pt" \
  --checkpoint-dir "$OUT/checkpoints" \
  2>&1 | tee "$OUT/training.log"
```

Or, equivalently, through the UI: Portal → Training → "Train Symon Chat" row → "Start 4,000-step run" → Confirm. The job appears in the Advanced tab's active run telemetry and writes to the same `$OUT` tree (SIGINT-safe, resumable from `latest.pt`).

### Comparison plan (to run after training completes on SYMON)

- Models under test:
  1. 36k FineWeb Base (`best.pt`, `aa7df6d5…`) — baseline.
  2. Chat SFT Baseline A (`runs/repro-36k/baseline-a/checkpoints/best.pt`, 100 steps).
  3. The new 4,000-step candidate (`runs/repro-36k/sft-chat-full-<ts>/checkpoints/best.pt`).
- Each is sampled through its native template: plain `User: …\nAssistant:` with `StreamingStopGuard` active. No ChatML.
- Task buckets: greetings, instruction formatting, practical & factual, multi-turn recall, plus the fresh unseen probe set. Pass counts, not loss alone.
- Flags to report: off-topic chatter, repetition, role/control-tag leaks (expected 0 across all three with `StreamingStopGuard`), invented tool access (should be 0; connector hook stays grounded).
- Connector status is reported separately from model quality — a `not_configured` connector is not a model failure.
- Receipt-only; no export, no serving swap, no deploy.

---

## What else was touched

- `PROJECT-MAP.md` — not rewritten here. A small addition to Runbook C (pointing at the new simplified dashboard endpoint and the `sft_chat_4000_from_36k` job id) and Runbook G (noting the Customer Chat switch and its API) is appropriate but deliberately bounded to a short block each, consistent with the receipt-only policy for this pass.
- No other PROJECT-MAP sections, receipts, or runbooks were modified.

## Clean-up list on the next pass (not part of this receipt)

- Parameterize `repro_sft.py`'s `COUNT` and `--max-steps` so the 100-step smoke and a 4,000-step full run share one runner cleanly, rather than relying on the direct `train_sft.py` call above.
- Add a lightweight `comparison.py` next to `repro_sft.py` that runs the three-way buckets above and emits a JSON diff so the comparison receipt is reproducible.
- First-party Symon example corpus seed (even 500 hand-authored dialogues) — unblocks the "plus suitable first-party examples" clause for future runs without depending on the UltraChat decision.
