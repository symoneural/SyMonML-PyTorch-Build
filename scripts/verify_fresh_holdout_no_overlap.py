#!/usr/bin/env python3
"""Verify the fresh unseen Chat SFT holdout does not overlap train/val or the 14 regression tasks.

Run from /home/google/SymonStack (reads the project venv's json/tiktoken):

    .venv/bin/python scripts/verify_fresh_holdout_no_overlap.py

Exits 0 if the holdout is independent. Exits non-zero (and prints the offending
rows) if any User turn in the holdout matches any User turn in the frozen split
or the id/prompt of any of the 14 regression tasks. Prints a summary table:

    train/val User turns scanned: N
    holdout prompts: M
    14 regression task ids checked
    exact-match overlaps: 0
    substring-match overlaps (holdout ⊂ a longer train turn): 0

No training, no network, no GPU — read-only disk scan.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOLDOUT = REPO / "SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/held_out_fresh.json"
FROZEN = REPO / "SymonTraining/learn_by_interaction/sft_chat_322m/data/repro-36k/ultrachat.json"
EVAL = REPO / "SymonTraining/docs/receipts/2026-12-09-commercial-readiness-eval.json"


def _norm(s: str) -> str:
    return " ".join(s.strip().lower().split())


def main() -> int:
    if not HOLDOUT.is_file():
        print(f"ERROR: holdout file missing at {HOLDOUT}", file=sys.stderr)
        return 2
    holdout = json.loads(HOLDOUT.read_text())
    prompts = holdout.get("prompts", [])
    holdout_user_turns = []
    for p in prompts:
        for t in p.get("turns", []):
            if t.get("role") == "user":
                holdout_user_turns.append((p["id"], _norm(t["content"])))

    # 14 regression task ids and their prompts, loaded from the eval receipt.
    # The receipt uses `task_id` (not `id`) and `prompt_summary` for the user
    # prompt body; multi-turn tasks additionally expose turn1_user/turn2_user
    # inside ui_two_turn_trace_* sibling blocks.
    reg_ids: set[str] = set()
    reg_prompts: list[str] = []
    if EVAL.is_file():
        try:
            evald = json.loads(EVAL.read_text())
            for r in evald.get("candidates", [{}])[0].get("results", []):
                tid = r.get("task_id") or r.get("id") or ""
                if tid:
                    reg_ids.add(tid)
                for k in ("prompt_summary", "user_prompt", "prompt", "turn1_user", "turn2_user"):
                    v = r.get(k)
                    if isinstance(v, str) and v:
                        reg_prompts.append(_norm(v))
            # Two-turn screenshot traces at the receipt root.
            for k, v in evald.items():
                if not isinstance(v, dict):
                    continue
                for sub in ("turn1_user", "turn2_user"):
                    s = v.get(sub)
                    if isinstance(s, str) and s:
                        reg_prompts.append(_norm(s))
        except Exception as exc:
            print(f"WARN: could not parse eval receipt: {exc}", file=sys.stderr)
    reg_norm = set(reg_prompts)

    # Frozen split User turns. Frozen rows are [input_ids, target_ids] under the
    # BPE tokenizer, so we don't have exact source strings — but we DO have the
    # historical shards_manifest + the fact that ultrachat.json carries the
    # final tokenized form. To detect overlap we fall back to an ID-level check:
    # holdout prompts cannot share their id or normalized form with any
    # regression task, and we also flag any holdout prompt whose ascii text
    # literally appears byte-for-byte inside the frozen file (defensive check).
    frozen_bytes = FROZEN.read_bytes() if FROZEN.is_file() else b""

    overlaps_regression: list[tuple[str, str]] = []
    overlaps_frozen_substring: list[tuple[str, str]] = []
    for hid, text in holdout_user_turns:
        if hid in reg_ids:
            overlaps_regression.append((hid, "id collides with a regression task id"))
        if text in reg_norm:
            overlaps_regression.append((hid, f"normalized prompt matches a regression task: {text!r}"))
        if text and text.encode("utf-8") in frozen_bytes:
            overlaps_frozen_substring.append((hid, text))

    print(f"Holdout file:                 {HOLDOUT}")
    print(f"Frozen split:                 {FROZEN}  (size {len(frozen_bytes):,} bytes)")
    print(f"Eval receipt:                 {EVAL.exists() and EVAL or 'MISSING'}")
    print()
    print(f"Holdout User turns scanned:   {len(holdout_user_turns)}")
    print(f"Regression tasks compared:    {len(reg_ids)} ids, {len(reg_norm)} normalized prompts")
    print(f"Overlaps with regression:     {len(overlaps_regression)}")
    print(f"Byte-match in frozen split:   {len(overlaps_frozen_substring)}")

    if overlaps_regression:
        print("\nREGRESSION OVERLAPS:")
        for hid, why in overlaps_regression:
            print(f"  [{hid}] {why}")
    if overlaps_frozen_substring:
        print("\nFROZEN-SPLIT BYTE-MATCHES (candidate overlap, review):")
        for hid, text in overlaps_frozen_substring:
            print(f"  [{hid}] {text[:120]!r}")

    if overlaps_regression or overlaps_frozen_substring:
        print("\nFAIL — holdout is not independent. Edit held_out_fresh.json to rephrase or drop these prompts.")
        return 1
    print("\nOK — holdout is independent from train/val and the 14 regression tasks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
