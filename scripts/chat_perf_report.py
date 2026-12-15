#!/usr/bin/env python3
"""Summarize the chat performance log (engine/api/data/chat_perf.jsonl).

Usage:
  .venv/bin/python scripts/chat_perf_report.py            # last 20 turns + summary
  .venv/bin/python scripts/chat_perf_report.py --last 50
  .venv/bin/python scripts/chat_perf_report.py --since 2026-12-15T18:00:00Z
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.chat_perf_log import log_path  # noqa: E402


def _median(values: list[float]) -> str:
    vals = [v for v in values if isinstance(v, (int, float))]
    return f"{statistics.median(vals):.0f}" if vals else "-"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=20)
    ap.add_argument("--since", default="")
    args = ap.parse_args()
    path = log_path(for_reading=True)
    if not path.exists():
        print(f"No log yet at {path}")
        return 0
    turns = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            t = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not args.since or str(t.get("ts", "")) >= args.since:
            turns.append(t)
    turns = turns[-args.last:]
    print(f"{len(turns)} turns from {path}\n")
    print(f"{'time':20} {'path':11} {'queue':>6} {'tools ms':>8} {'1st word':>8} {'total':>7} {'tok/s':>6} {'out tok':>7}  tools")
    for t in turns:
        mcp = t.get("mcp") or {}
        tools = ", ".join(f"{x['tool'].split('::')[-1]}:{x.get('status')}" for x in mcp.get("tools") or []) or "-"
        print(
            f"{t.get('ts', ''):20} {t.get('path', ''):11} {str(t.get('queue_wait_ms', '-')):>6} "
            f"{str(t.get('mcp_ms', '-')):>8} {str(t.get('ttft_ms', '-')):>8} {str(t.get('total_ms', '-')):>7} "
            f"{str(t.get('tok_per_sec', '-')):>6} {str(t.get('completion_tokens', '-')):>7}  {tools}"
            + (f"  ERROR: {t['error']}" if t.get("error") else "")
        )
    if not turns:
        return 0
    tool_calls = Counter()
    tool_fail = Counter()
    for t in turns:
        for x in (t.get("mcp") or {}).get("tools") or []:
            tool_calls[x["tool"]] += 1
            if x.get("status") != "ok":
                tool_fail[x["tool"]] += 1
    print("\nSummary")
    print(f"  median time to first word : {_median([t.get('ttft_ms') for t in turns])} ms")
    print(f"  median tool routing time  : {_median([t.get('mcp_ms') for t in turns])} ms")
    print(f"  median total time         : {_median([t.get('total_ms') for t in turns])} ms")
    print(f"  median speed              : {_median([t.get('tok_per_sec') for t in turns])} tok/s")
    print(f"  errors / aborted          : {sum(t.get('path') == 'error' for t in turns)} / {sum(t.get('path') == 'aborted' for t in turns)}")
    for tool, n in tool_calls.most_common():
        print(f"  tool {tool:48s} {n} call(s), {tool_fail[tool]} failed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
