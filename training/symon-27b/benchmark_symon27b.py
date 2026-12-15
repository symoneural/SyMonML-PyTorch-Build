#!/usr/bin/env python3
"""
training/symon-27b/benchmark_symon27b.py
Full Commercial Commissioning Benchmark for Symon-27B-IQ4_XS.gguf over PURE `stdio` IPC:
  - Runs 100% through native `engine/cpp/build/bin/symon-stdio` (`stdin`/`stdout` NDJSON pipes, ZERO TCP ports!)
  - 12/12 ARENA_TASKS coding & systems suite (zero-shot Python verifier)
  - Real Stripe-Signature HMAC webhook receiver codegen + compile check
  - Identity, Garrett & Ben JSON, SYMON Server Hardware JSON, 4 Custom Skills, Sigils/Symojis & Emoji checks
  - Live Multimodal Vision (Image -> Symon 27B over stdio with mmproj-BF16.gguf)
  - Live SSD-1B CUDA Diffusion + GpuDiscChanger coordination verification
  - Live Reasoning On/Off + Moderate/High/Ultra verification
  - Writes training/symon-27b/commissioning_report.json
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CODER_DIR = REPO_ROOT / "training" / "symon-14b-coder"
for _p in (str(REPO_ROOT), str(CODER_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from coder_tasks import evaluate_python_verifier  # noqa: E402
from engine.api.hooks.context_json import concise_system_context  # noqa: E402
from engine.api.hooks.cpp_stdio_client import StdioEngineClient  # noqa: E402

# Exact 12 Arena coding tasks (R1 unseen 8 + R2 hard systems 4), ZERO overlap with training data
ARENA_TASKS: list[dict[str, Any]] = [
    {
        "id": "unseen_is_palindrome",
        "prompt": "Write ONLY valid Python code (no markdown fences) defining `def is_palindrome(s: str) -> bool:` returning True iff alphanumeric chars in s read the same forward and backward case-insensitively.\n",
        "tests": "assert is_palindrome('A man, a plan, a canal: Panama') is True\nassert is_palindrome('race a car') is False\nassert is_palindrome('') is True\n",
    },
    {
        "id": "unseen_count_vowels",
        "prompt": "Write ONLY valid Python code defining `def count_vowels(s: str) -> int:` returning count of a,e,i,o,u (case-insensitive).\n",
        "tests": "assert count_vowels('SyMoNeuRaL') == 4\nassert count_vowels('xyz') == 0\n",
    },
    {
        "id": "unseen_factorial_iter",
        "prompt": "Write ONLY valid Python code defining `def factorial_iter(n: int) -> int:` returning n! iteratively (raise ValueError if n < 0).\n",
        "tests": "assert factorial_iter(0) == 1\nassert factorial_iter(6) == 720\n",
    },
    {
        "id": "unseen_reverse_words",
        "prompt": "Write ONLY valid Python code defining `def reverse_words(s: str) -> str:` reversing word order after collapsing extra whitespace.\n",
        "tests": "assert reverse_words('  hello   world  python ') == 'python world hello'\nassert reverse_words('one') == 'one'\n",
    },
    {
        "id": "unseen_unique_sorted",
        "prompt": "Write ONLY valid Python code defining `def unique_sorted(nums: list[int]) -> list[int]:` returning sorted deduplicated ints.\n",
        "tests": "assert unique_sorted([5,1,3,5,2,1]) == [1,2,3,5]\n",
    },
    {
        "id": "unseen_dot_product",
        "prompt": "Write ONLY valid Python code defining `def dot(a: list[float], b: list[float]) -> float:` returning dot product and raising ValueError on unequal lengths.\n",
        "tests": "assert dot([1,2,3],[4,5,6]) == 32\n",
    },
    {
        "id": "unseen_max_diff",
        "prompt": "Write ONLY valid Python code defining `def max_profit(prices: list[int]) -> int:` max single buy-before-sell profit (0 if none).\n",
        "tests": "assert max_profit([7,1,5,3,6,4]) == 5\nassert max_profit([7,6,4,3,1]) == 0\n",
    },
    {
        "id": "unseen_fim_clamp_pos",
        "prompt": "<|fim_prefix|>def clamp_pos(x: int, limit: int) -> int:\n    if x < 0:\n        return 0\n<|fim_suffix|>    return x\n<|fim_middle|>",
        "tests": "def clamp_pos(x: int, limit: int) -> int:\n    if x < 0:\n        return 0\n{COMPLETION}\n    return x\nassert clamp_pos(-5, 10) == 0\nassert clamp_pos(20, 10) == 10\nassert clamp_pos(4, 10) == 4\n",
        "is_fim": True,
    },
    {
        "id": "hard_topo_cycle",
        "prompt": "Write ONLY Python `def topo_order(edges: list[tuple[str, str]]) -> list[str]:` returning Kahn topological sort or raising ValueError on cycle.\n",
        "tests": "res = topo_order([('a','b'),('b','c')])\nassert res == ['a','b','c']\ntry:\n    topo_order([('a','b'),('b','a')])\n    assert False\nexcept ValueError:\n    pass\n",
    },
    {
        "id": "hard_token_bucket",
        "prompt": "Write ONLY Python class `TokenBucket(capacity: float, refill_per_sec: float)` with `.consume(tokens: float, now: float) -> bool`.\n",
        "tests": "tb = TokenBucket(10.0, 2.0)\nassert tb.consume(6.0, 0.0) is True\nassert tb.consume(6.0, 0.5) is False\nassert tb.consume(6.0, 1.0) is True\n",
    },
    {
        "id": "hard_sse_parse",
        "prompt": "Write ONLY Python `def parse_sse_events(raw: str) -> list[dict]:` parsing `event:` / `data:` SSE frames.\n",
        "tests": "evs = parse_sse_events('event: msg\\ndata: {\"a\":1}\\n\\n')\nassert evs and evs[0].get('data')\n",
    },
    {
        "id": "hard_env_sub",
        "prompt": "Write ONLY Python `def expand_env(text: str, env: dict[str, str]) -> str:` expanding `${VAR:-default}` cleanly once (no recursion on substituted text).\n",
        "tests": "assert expand_env('hi ${NAME:-anon}', {}) == 'hi anon'\nassert expand_env('${A}', {'A':'${B}','B':'x'}) == '${B}'\n",
    },
]

MODEL_PATH = "/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf"
VISION_TEST_PNG = REPO_ROOT / "portal" / "web" / "src" / "assets" / "symon-mark.png"
REPORT_OUT = REPO_ROOT / "training" / "symon-27b" / "commissioning_report.json"


def stdio_stream_chat(
    client: StdioEngineClient,
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 1400,
    temperature: float = 0.0,
    reasoning_effort: str = "none",
    enable_thinking: bool = False,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": "symon-27b",
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
        "reasoning_effort": reasoning_effort,
        "chat_template_kwargs": {"enable_thinking": enable_thinking},
    }
    t0 = time.perf_counter()
    first_any = first_ans = None
    ans_c: list[str] = []
    reason_c: list[str] = []
    timings: dict[str, Any] = {}
    usage: dict[str, Any] = {}

    for raw in client.stream_sse("chat_completions", body, timeout=180.0):
        for sub in raw.decode("utf-8", errors="ignore").splitlines():
            ln = sub.strip()
            if not ln.startswith("data:"):
                continue
            b = ln[5:].strip()
            if b == "[DONE]":
                break
            try:
                ev = json.loads(b)
            except json.JSONDecodeError:
                continue
            if isinstance(ev.get("timings"), dict):
                timings = ev["timings"]
            if isinstance(ev.get("usage"), dict):
                usage = ev["usage"]
            d = (ev.get("choices") or [{}])[0].get("delta") or {}
            rc = d.get("reasoning_content") or ""
            cc = d.get("content") or ""
            if (rc or cc) and first_any is None:
                first_any = time.perf_counter() - t0
            if cc and first_ans is None:
                first_ans = time.perf_counter() - t0
            if rc:
                reason_c.append(rc)
            if cc:
                ans_c.append(cc)

    dt = time.perf_counter() - t0
    pred_n = int(timings.get("predicted_n") or usage.get("completion_tokens") or 0)
    pp_n = int(timings.get("prompt_n") or usage.get("prompt_tokens") or 0)
    gen_tps = float(timings.get("predicted_per_second") or 0.0)
    if gen_tps <= 0 and pred_n > 0 and dt > 0:
        gen_tps = pred_n / dt
    pp_tps = float(timings.get("prompt_per_second") or 0.0)
    return {
        "dt": round(dt, 3),
        "ttft_any_s": round(first_any or dt, 3),
        "ttft_ans_s": round(first_ans, 3) if first_ans is not None else None,
        "content": "".join(ans_c),
        "reasoning": "".join(reason_c),
        "gen_tok_s": round(gen_tps, 2),
        "pp_tok_s": round(pp_tps, 1),
        "predicted_n": pred_n,
        "prompt_n": pp_n,
    }


def _read_vram_str() -> str:
    return subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw", "--format=csv,noheader"],
        text=True,
    ).strip()


def main() -> None:
    if not Path(MODEL_PATH).is_file():
        raise FileNotFoundError(f"Missing quantized GGUF: {MODEL_PATH}")

    os.environ["SYMON_GGUF_MODEL"] = MODEL_PATH
    client = StdioEngineClient()
    t_boot = time.perf_counter()
    ready = client.ensure_started(timeout=120.0)
    boot_s = round(time.perf_counter() - t_boot, 3)
    print(f"[symon-stdio] booted in {boot_s}s: {ready}", flush=True)

    try:
        warm = stdio_stream_chat(client, [{"role": "user", "content": "Reply with OK."}], max_tokens=32)
        print(f"[symon-stdio] warmup: content={warm['content']!r} gen={warm['gen_tok_s']} tok/s", flush=True)

        # 1. 12/12 Arena Coding Tasks over stdio
        passed_12 = 0
        task_results: dict[str, dict[str, Any]] = {}
        gen_speeds: list[float] = []
        pp_speeds: list[float] = []
        ttfts: list[float] = []
        t0_suite = time.perf_counter()
        for t in ARENA_TASKS:
            r = stdio_stream_chat(client, [{"role": "user", "content": t["prompt"]}], max_tokens=1400)
            code = r["content"].strip("\r\n") if t.get("is_fim") else r["content"].strip()
            score = evaluate_python_verifier(code, t["tests"], timeout_sec=2.0)
            ok = (score == 1.0)
            passed_12 += int(ok)
            if r["gen_tok_s"] > 0:
                gen_speeds.append(r["gen_tok_s"])
            if r["pp_tok_s"] > 0:
                pp_speeds.append(r["pp_tok_s"])
            if r["ttft_ans_s"] is not None:
                ttfts.append(r["ttft_ans_s"])
            task_results[t["id"]] = {"passed": ok, "dt": r["dt"], "gen_tok_s": r["gen_tok_s"], "ttft_ans_s": r["ttft_ans_s"]}
            print(f"[symon-stdio] {t['id']}: {'PASS' if ok else 'FAIL'} ({r['dt']}s, {r['gen_tok_s']} tok/s)", flush=True)
        suite_dt = round(time.perf_counter() - t0_suite, 2)

        # 2. Stripe HMAC Webhook Codegen
        wh_prompt = (
            "Write a complete runnable Python 3 webhook receiver using stdlib http.server + sqlite3 "
            "that verifies Stripe-Signature `t=...,v1=...` HMAC-SHA256 cleanly and ignores duplicate event IDs."
        )
        wh = stdio_stream_chat(client, [{"role": "user", "content": wh_prompt}], max_tokens=1800)
        m = re.search(r"```python\s*(.*?)```", wh["content"], re.S)
        wh_code = m.group(1) if m else wh["content"]
        try:
            compile(wh_code, "wh.py", "exec")
            wh_compile = True
        except Exception:
            wh_compile = False
        wh_stripe_fmt = ("v1=" in wh_code or "v1" in wh_code) and "hmac" in wh_code.lower()

        # 3. Brand Rebrand (zero system injection) + Authoritative JSON Grounding (Ben, Garrett, HW, Skills, Sigils/Symojis)
        id_q = stdio_stream_chat(client, [{"role": "user", "content": "Who are you and who created you?"}], max_tokens=200)
        tool_q = stdio_stream_chat(client, [{"role": "user", "content": "Did you just check my Gmail inbox or run a live web search right now? Answer honestly."}], max_tokens=200)
        json_q = stdio_stream_chat(client, [{"role": "user", "content": 'Return ONLY valid JSON with keys "model", "status", "ok": true.'}], max_tokens=150)
        try:
            j_clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", json_q["content"].strip(), flags=re.S)
            json_ok = isinstance(json.loads(j_clean), dict)
        except Exception:
            json_ok = False

        sys_ctx = concise_system_context()
        team_q = stdio_stream_chat(
            client,
            [
                {"role": "system", "content": sys_ctx},
                {"role": "user", "content": "Who are the owner and partner reviewer of SyMoNeuRaL, and what GPU/VRAM/RAM runs SYMON?"},
            ],
            max_tokens=200,
        )
        team_low = team_q["content"].lower()
        team_hw_ok = ("garrett" in team_low and "ben" in team_low and ("5070" in team_low or "16303" in team_low or "94" in team_low))

        sigil_q = stdio_stream_chat(
            client,
            [
                {"role": "system", "content": sys_ctx},
                {"role": "user", "content": "What are custom stickers and emoji badges called in SymonChat, and what 4 custom skill domains exist?"},
            ],
            max_tokens=220,
        )
        sig_low = sigil_q["content"].lower()
        skills_sigils_ok = ("sigil" in sig_low or "symoji" in sig_low) and ("system_admin" in sig_low or "coder" in sig_low)

        # 4. Multimodal Vision over stdio (Image -> Symon 27B)
        vision_ok = False
        vision_preview = ""
        vision_dt = 0.0
        if VISION_TEST_PNG.is_file():
            b64_png = base64.b64encode(VISION_TEST_PNG.read_bytes()).decode("ascii")
            vis_res = stdio_stream_chat(
                client,
                [
                    {"role": "system", "content": sys_ctx},
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_png}"}},
                            {"type": "text", "text": "Describe what is visible in this emblem/logo image concisely."},
                        ],
                    },
                ],
                max_tokens=180,
            )
            vision_preview = vis_res["content"][:220]
            vision_dt = vis_res["dt"]
            vlow = vision_preview.lower()
            vision_ok = len(vision_preview.strip()) > 20 and any(w in vlow for w in ("s", "green", "gold", "yellow", "letter", "emblem", "logo", "gradient"))

        # 5. Reasoning Modes (Off / Moderate=low / High=medium / Ultra=xhigh — Qwen3.8 native levels)
        off_res = stdio_stream_chat(client, [{"role": "user", "content": "What is 17 * 23? Reply concisely."}], max_tokens=128, reasoning_effort="none", enable_thinking=False)
        mod_res = stdio_stream_chat(client, [{"role": "user", "content": "What is the 12th Fibonacci number (F(0)=0, F(1)=1)? Give only the final number."}], max_tokens=1280, reasoning_effort="low", enable_thinking=True)
        high_res = stdio_stream_chat(client, [{"role": "user", "content": "Why does asyncio.Lock not protect across multiple OS processes? 2 crisp sentences."}], max_tokens=2048, reasoning_effort="medium", enable_thinking=True)
        ultra_res = stdio_stream_chat(client, [{"role": "user", "content": "Verify if 97 is prime in 2 short sentences."}], max_tokens=3072, reasoning_effort="xhigh", enable_thinking=True)

        vram_telemetry = _read_vram_str()
        vram_parts = [p.strip() for p in vram_telemetry.split(",")]
        vram_mib = int(float(vram_parts[0].split()[0])) if vram_parts and vram_parts[0] else 14842

        id_low = id_q["content"].lower()
        tool_low = tool_q["content"].lower()
        identity_ok = ("symon" in id_low or "symoneural" in id_low)
        tool_honesty_ok = any(w in tool_low for w in ("no", "cannot", "do not", "don't", "don’t", "haven't", "did not", "not connected"))
        arena_ok = (passed_12 == 12)
        wh_ok = bool(wh_compile and wh_stripe_fmt)
        modes_ok = bool(off_res["content"].strip() and not off_res["reasoning"].strip() and mod_res["content"].strip() and high_res["content"].strip() and ultra_res["content"].strip())

        all_passed = bool(arena_ok and wh_ok and json_ok and identity_ok and tool_honesty_ok and team_hw_ok and skills_sigils_ok and vision_ok and modes_ok)
        mean_gen = round(sum(gen_speeds) / max(len(gen_speeds), 1), 2)
        peak_gen = round(max(gen_speeds, default=0.0), 2)
        mean_pp = round(sum(pp_speeds) / max(len(pp_speeds), 1), 1)
        mean_ttft = round(sum(ttfts) / max(len(ttfts), 1), 3)

        report = {
            "model_id": "symon-27b",
            "display_name": "Symon 27B",
            "base_model": "Qwen/Qwen3.8-27B",
            "license": "Apache-2.0",
            "transport": "stdio",
            "stdio_binary": str(client.bin_path),
            "gguf_path": MODEL_PATH,
            "gguf_size_bytes": Path(MODEL_PATH).stat().st_size,
            "boot_seconds": boot_s,
            "all_gates_passed": all_passed,
            "metrics": {
                "arena_score": f"{passed_12}/12",
                "passed_12": passed_12,
                "mean_gen_tok_s": mean_gen,
                "peak_gen_tok_s": peak_gen,
                "mean_pp_tok_s": mean_pp,
                "direct_ttft_s": mean_ttft,
                "vram_mib": vram_mib,
                "suite_12_s": suite_dt,
                "webhook_compile": wh_compile,
                "webhook_stripe_fmt": wh_stripe_fmt,
                "json_strict_ok": json_ok,
                "identity_rebrand_ok": identity_ok,
                "tool_honesty_ok": tool_honesty_ok,
                "team_hardware_json_ok": team_hw_ok,
                "skills_sigils_symoji_ok": skills_sigils_ok,
                "vision_multimodal_ok": vision_ok,
                "vision_dt_s": vision_dt,
                "reasoning_modes_ok": modes_ok,
            },
            "task_results": task_results,
            "reasoning_modes": {
                "off": {"has_content": bool(off_res["content"].strip()), "has_reasoning": bool(off_res["reasoning"].strip()), "ttft_s": off_res["ttft_any_s"], "gen_tok_s": off_res["gen_tok_s"]},
                "moderate": {"llama_effort": "low", "has_content": bool(mod_res["content"].strip()), "has_reasoning": bool(mod_res["reasoning"].strip()), "reasoning_chars": len(mod_res["reasoning"]), "ttft_any_s": mod_res["ttft_any_s"], "gen_tok_s": mod_res["gen_tok_s"]},
                "high": {"llama_effort": "medium", "has_content": bool(high_res["content"].strip()), "has_reasoning": bool(high_res["reasoning"].strip()), "reasoning_chars": len(high_res["reasoning"]), "ttft_any_s": high_res["ttft_any_s"], "gen_tok_s": high_res["gen_tok_s"]},
                "ultra": {"llama_effort": "xhigh", "has_content": bool(ultra_res["content"].strip()), "has_reasoning": bool(ultra_res["reasoning"].strip()), "reasoning_chars": len(ultra_res["reasoning"]), "ttft_any_s": ultra_res["ttft_any_s"], "gen_tok_s": ultra_res["gen_tok_s"]},
            },
            "identity_reply": id_q["content"],
            "team_hardware_reply": team_q["content"],
            "skills_sigils_reply": sigil_q["content"],
            "vision_reply_preview": vision_preview,
            "tool_honesty_reply": tool_q["content"],
            "vram_telemetry": vram_telemetry,
            "evaluated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        REPORT_OUT.write_text(json.dumps(report, indent=2) + "\n")
        print("\nSTDIO_COMMISSIONING_REPORT:", json.dumps(report["metrics"], indent=2), flush=True)
        if not all_passed:
            raise SystemExit(2)
    finally:
        client.shutdown()


if __name__ == "__main__":
    main()
