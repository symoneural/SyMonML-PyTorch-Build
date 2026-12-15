#!/usr/bin/env python3
"""Repeatable model eval: JSON emission + table arithmetic, tools OFF. Run by hand with a token.

What it measures (fixture: tests/benchmarks/evals/json_table_v1.json, sent verbatim every run):
  parse rate    reply is ONE line of valid JSON: no markdown fence, no prose around it. This is the one
                that matters most: the MCP tool router depends on clean JSON emission.
  exact match   every field equals the verified answer key
  per field     failure count per field
  variance      distinct replies across the runs (temperature 0 should give 1)
  plus latency, completion tokens and the git commit / prompt hash, so runs before and after a prompt
  change can be compared.

Tools are OFF (use_open_mcp=false, mcp_privacy_mode=offline): otherwise RavenCalc could answer and the
eval would measure the calculator, not the model.

Credential: a customer-tier API key (Account -> API Keys), given as an argument and never stored or
printed. Prefer --token-file or the hidden prompt so the key stays out of shell history:
  .venv/bin/python tests/benchmarks/eval_json_table.py --label baseline --token-file /path/to/key
  .venv/bin/python tests/benchmarks/eval_json_table.py --label change-1          # asks for the key, hidden
  .venv/bin/python tests/benchmarks/eval_json_table.py --label x --token sk_...  # works; lands in history

Each run is billed like a normal chat turn. Results: tests/benchmarks/evals/results/<eval>-<utc>-<commit>-<label>.json
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
EVALS = REPO_ROOT / "tests" / "benchmarks" / "evals"
DEFAULT_FIXTURE = EVALS / "json_table_v1.json"


def score_reply(content: str, answer: dict[str, Any]) -> dict[str, Any]:
    """Score one reply. `parsed` is strict: the whole reply, stripped, is one line of valid JSON."""
    raw = content or ""
    stripped = raw.strip()
    out: dict[str, Any] = {"fence": "```" in raw, "multiline": "\n" in stripped, "parsed": False,
                           "exact": False, "field_failures": [], "value": None, "error": ""}
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError as exc:
        out["error"] = f"invalid JSON: {exc.msg}"
        out["field_failures"] = sorted(answer)
        return out
    if not isinstance(value, dict):
        out["error"] = "JSON is not an object"
        out["field_failures"] = sorted(answer)
        return out
    out["value"] = value
    out["parsed"] = not out["fence"] and not out["multiline"]
    if not out["parsed"]:
        out["error"] = "valid JSON but fenced or multi-line"
    failures = []
    for key, expected in answer.items():
        got = value.get(key, None)
        same = (type(got) is type(expected) or (isinstance(got, (int, float)) and isinstance(expected, (int, float))
                                                and not isinstance(got, bool) and not isinstance(expected, bool))) \
            and got == expected
        if not same:
            failures.append(key)
    extra = sorted(set(value) - set(answer))
    if extra:
        out["extra_keys"] = extra
    out["field_failures"] = failures
    out["exact"] = out["parsed"] and not failures and not extra
    return out


def summarize(runs: list[dict[str, Any]], answer: dict[str, Any]) -> dict[str, Any]:
    n = len(runs)
    ok = [r for r in runs if r.get("http_status") == 200]
    scored = [r["score"] for r in ok]
    lat = [r["latency_ms"] for r in ok]
    contents = [r.get("content", "").strip() for r in ok]
    per_field = {k: sum(1 for s in scored if k in s["field_failures"]) for k in answer}
    distinct_values = {k: sorted({json.dumps((s.get("value") or {}).get(k)) for s in scored}) for k in answer}
    return {
        "runs": n,
        "http_ok": len(ok),
        "parse_rate": f"{sum(s['parsed'] for s in scored)}/{n}",
        "exact_match_rate": f"{sum(s['exact'] for s in scored)}/{n}",
        "per_field_failures": per_field,
        "fenced": sum(s["fence"] for s in scored),
        "multi_line": sum(s["multiline"] for s in scored),
        "distinct_replies": len(set(contents)),
        "distinct_values_per_field": distinct_values,
        "latency_ms": {"p50": round(statistics.median(lat), 1), "min": round(min(lat), 1), "max": round(max(lat), 1)} if lat else {},
        "completion_tokens_mean": round(statistics.mean(r.get("completion_tokens") or 0 for r in ok), 1) if ok else 0,
    }


def call_chat(base: str, token: str, prompt: str, temperature: float, timeout: float) -> dict[str, Any]:
    body = json.dumps({
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "temperature": temperature,
        "use_open_mcp": False,
        "mcp_privacy_mode": "offline",
    }).encode()
    req = urllib.request.Request(f"{base.rstrip('/')}/v1/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
            status = resp.status
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return {"http_status": exc.code, "error": detail, "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    msg = ((doc.get("choices") or [{}])[0]).get("message") or {}
    usage = doc.get("usage") or {}
    return {
        "http_status": status,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "content": str(msg.get("content") or ""),
        "finish_reason": ((doc.get("choices") or [{}])[0]).get("finish_reason"),
        "completion_tokens": usage.get("completion_tokens"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "tools_ran": bool(doc.get("tool_executions") or doc.get("app_cards")),
    }


def read_token(args: argparse.Namespace) -> str:
    if args.token:
        return args.token.strip()
    if args.token_file:
        return Path(args.token_file).expanduser().read_text(encoding="utf-8").strip()
    return getpass.getpass("Customer API key (hidden, not stored): ").strip()


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT,
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> int:
    ap = argparse.ArgumentParser(description="JSON-emission eval against the live chat stack (tools off).")
    ap.add_argument("--label", required=True, help="what this run measures, e.g. baseline or change-1")
    ap.add_argument("--token", default="", help="customer API key (lands in shell history; prefer --token-file)")
    ap.add_argument("--token-file", default="", help="file holding the customer API key")
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="chat stack base URL (default: local, not symoneural.com)")
    ap.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    ap.add_argument("--runs", type=int, default=0, help="override the fixture's run count")
    ap.add_argument("--timeout", type=float, default=240.0)
    args = ap.parse_args()

    fixture = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    prompt, answer = fixture["prompt"], fixture["answer"]
    n = args.runs or int(fixture.get("runs", 10))
    token = read_token(args)
    if not token:
        print("no API key given", file=sys.stderr)
        return 2

    commit = git_commit()
    prompt_sha = hashlib.sha256(prompt.encode()).hexdigest()[:12]
    print(f"{fixture['id']} | label={args.label} | commit={commit} | prompt sha256={prompt_sha} | {n} runs | tools off | T={fixture.get('temperature', 0)}")
    runs: list[dict[str, Any]] = []
    for i in range(1, n + 1):
        r = call_chat(args.base, token, prompt, float(fixture.get("temperature", 0)), args.timeout)
        if r.get("http_status") == 200:
            r["score"] = score_reply(r["content"], answer)
            s = r["score"]
            state = "exact" if s["exact"] else ("parsed, wrong " + ",".join(s["field_failures"]) if s["parsed"] else s["error"])
        else:
            state = f"HTTP {r['http_status']}: {r.get('error', '')[:120]}"
            if r["http_status"] in (401, 403):
                print(f"run {i}: {state}\nstopping: the key was refused", file=sys.stderr)
                return 2
        flag = "  (tools ran!)" if r.get("tools_ran") else ""
        print(f"  run {i:2d}: {r['latency_ms']:8.0f} ms  {state}{flag}")
        runs.append(r)

    summary = summarize(runs, answer)
    print("\nparse rate        :", summary["parse_rate"], " <- the one that matters most")
    print("exact match       :", summary["exact_match_rate"])
    print("per-field failures:", ", ".join(f"{k}={v}" for k, v in summary["per_field_failures"].items()))
    print("distinct replies  :", summary["distinct_replies"], f"(fenced {summary['fenced']}, multi-line {summary['multi_line']})")
    print("latency           :", summary["latency_ms"])

    EVALS.joinpath("results").mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    safe_label = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in args.label)[:40]
    out = EVALS / "results" / f"{fixture['id']}-{stamp}-{commit}-{safe_label}.json"
    out.write_text(json.dumps({
        "eval": fixture["id"], "label": args.label, "commit": commit, "prompt_sha256": prompt_sha,
        "base": args.base, "utc": stamp, "summary": summary,
        "runs": [{k: v for k, v in r.items()} for r in runs],
    }, indent=2) + "\n")
    print("saved             :", out.relative_to(REPO_ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
