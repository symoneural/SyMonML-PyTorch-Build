#!/usr/bin/env python3
"""
training/evals/unified_capability_eval.py
=========================================
Objective end-to-end capability & routing evaluator for Symon 27B under the
Unified Assistant Architecture (no separate mode toggles or Effort switches).

Usage:
  PYTHONPATH=/home/google/SymonStack:/home/google/SymonStack/engine/api \
    .venv/bin/python training/evals/unified_capability_eval.py [--json]
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
API_DIR = REPO_ROOT / "engine" / "api"
for p in (str(REPO_ROOT),):
    if p not in sys.path:
        sys.path.insert(0, p)

from engine.api.hooks.cpp_openweight import cpp_chat_completion
from engine.api.hooks.cpp_stdio_client import get_stdio_engine
from engine.api.hooks.open_mcp_gateway import OpenMcpGateway
from engine.api.hooks.open_mcp_orchestrator import (
    _format_tool_selection_system_block,
    _merge_leading_system,
    _strip_b64_for_tool_select,
    parse_model_tool_calls,
    select_candidate_tools,
)

TINY_B64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="


def _extract_code_block(text: str, lang: str) -> str:
    m = re.search(rf"```{lang}\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else ""


def run_eval() -> dict[str, Any]:
    tmp = tempfile.TemporaryDirectory()
    gw = OpenMcpGateway(cache_db_path=Path(tmp.name) / "eval_mcp.sqlite3")
    results: list[dict[str, Any]] = []

    def _run_phase1(prompt_msgs: list[dict[str, Any]], has_img: bool = False) -> tuple[list[dict[str, Any]], str, list[dict[str, Any]], float]:
        t0 = time.perf_counter()
        last_txt = ""
        for m in reversed(prompt_msgs):
            if m["role"] == "user":
                c = m["content"]
                last_txt = (
                    " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict) and p.get("type") == "text").strip()
                    if isinstance(c, list)
                    else str(c)
                )
                break
        cands = select_candidate_tools(gw, last_txt, category="unified", has_attached_image=has_img)
        if not cands:
            return [], "", [], round(time.perf_counter() - t0, 2)
        block = _format_tool_selection_system_block(cands, "unified")
        p1_msgs = _merge_leading_system(_strip_b64_for_tool_select(prompt_msgs), block)
        res = cpp_chat_completion({
            "messages": p1_msgs,
            "stream": False,
            "reasoning_enabled": False,
            "max_tokens": 512,
            "temperature": 0.2,
        })
        txt = ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return cands, txt, parse_model_tool_calls(txt), round(time.perf_counter() - t0, 2)

    try:
        # 1. Casual chat + unified default reasoning (no explicit flags)
        t0 = time.perf_counter()
        cands1, _, calls1, _ = _run_phase1([{"role": "user", "content": "Briefly explain why SQLite WAL improves concurrent reads in 2 sentences."}])
        r1 = cpp_chat_completion({"messages": [{"role": "user", "content": "Briefly explain why SQLite WAL improves concurrent reads in 2 sentences."}], "stream": False})
        txt1 = ((r1.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        ok1 = len(cands1) == 0 and len(calls1) == 0 and "WAL" in txt1.upper() and "<tool_call>" not in txt1
        results.append({"name": "1_unified_chat_and_grounding", "ok": ok1, "sec": round(time.perf_counter() - t0, 2), "detail": f"chars={len(txt1)}"})

        # 2. Math accuracy under unified default (internal thinking active, reasoning_content filtered cleanly when omitted)
        t0 = time.perf_counter()
        math_q = "Solve both exactly and clearly: (a) how many trailing zeros does 1000! have? (b) what is 17^-1 mod 101?"
        r2 = cpp_chat_completion({"messages": [{"role": "user", "content": math_q}], "stream": False})
        txt2 = ((r2.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        reas2 = ((r2.get("choices") or [{}])[0].get("message") or {}).get("reasoning_content") or ""
        comp_tok2 = int((r2.get("usage") or {}).get("completion_tokens") or 0)
        ok2 = ("249" in txt2) and bool(re.search(r"\b6\b", txt2)) and (comp_tok2 > max(200, len(txt2) // 3)) and (reas2 == "")
        results.append({"name": "2_math_unified_default_reasoning", "ok": ok2, "sec": round(time.perf_counter() - t0, 2), "detail": f"comp_tok={comp_tok2}, vis_chars={len(txt2)}"})

        # 3. Python code generation without Code mode toggle
        t0 = time.perf_counter()
        r3 = cpp_chat_completion({
            "messages": [{"role": "user", "content": "Write a thread-safe Python LRUCache class using OrderedDict and a concise 2-line explanation."}],
            "stream": False,
        })
        txt3 = ((r3.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        py_src = _extract_code_block(txt3, "python")
        ast_ok = False
        if py_src:
            try:
                ast.parse(py_src)
                ast_ok = "OrderedDict" in py_src and "class LRUCache" in py_src
            except SyntaxError:
                ast_ok = False
        results.append({"name": "3_code_generation_no_mode_button", "ok": ast_ok, "sec": round(time.perf_counter() - t0, 2), "detail": f"py_chars={len(py_src)}"})

        # 4. Vector SVG sticker / Symoji without Sigils mode toggle
        t0 = time.perf_counter()
        cands4, _, calls4, _ = _run_phase1([{"role": "user", "content": "Create a sleek geometric emerald owl sticker SVG badge."}])
        r4 = cpp_chat_completion({
            "messages": [{"role": "user", "content": "Create a sleek geometric emerald owl sticker SVG badge."}],
            "stream": False,
        })
        txt4 = ((r4.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        svg_src = _extract_code_block(txt4, "svg")
        if not svg_src and "<svg" in txt4 and "</svg>" in txt4:
            m_svg = re.search(r"<svg[\s\S]*?</svg>", txt4, re.I)
            svg_src = m_svg.group(0) if m_svg else ""
        ok4 = len(cands4) == 0 and "<svg" in svg_src and "</svg>" in svg_src and "viewBox" in svg_src
        results.append({"name": "4_svg_sigil_direct_no_mode_button", "ok": ok4, "sec": round(time.perf_counter() - t0, 2), "detail": f"svg_chars={len(svg_src)}"})

        # 5. Raster image generation tool call without Image tab
        cands5, p1_5, calls5, dt5 = _run_phase1([{"role": "user", "content": "Generate a photorealistic image of a red fox sitting in fresh snow at sunrise."}])
        ok5 = any(c["server_id"] == "symon_creative_studio" and c["tool_name"] == "generate_raster_image" for c in calls5)
        results.append({"name": "5_raster_image_auto_tool_select", "ok": ok5, "sec": dt5, "detail": f"calls={[c['tool_name'] for c in calls5]} | raw={p1_5[:120]}"})

        # 6. Raster PNG sticker tool call vs SVG discretion
        cands6, p1_6, calls6, dt6 = _run_phase1([{"role": "user", "content": "Create an illustrated 3D transparent PNG sticker of a happy cyberpunk corgi."}])
        ok6 = any(c["server_id"] == "symon_creative_studio" and c["tool_name"] == "render_png_sticker" for c in calls6)
        results.append({"name": "6_raster_sticker_auto_tool_select", "ok": ok6, "sec": dt6, "detail": f"calls={[c['tool_name'] for c in calls6]} | raw={p1_6[:120]}"})

        # 7a. Attached photo -> cutout sticker vs 7b. Attached photo -> vision question
        cands7a, p1_7a, calls7a, dt7a = _run_phase1(
            [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": TINY_B64}}, {"type": "text", "text": "Remove the background and turn this photo into a transparent sticker."}]}],
            has_img=True,
        )
        ok7a = any(c["tool_name"] == "cutout_attached_sticker" for c in calls7a)
        results.append({"name": "7a_attached_photo_cutout_tool_select", "ok": ok7a, "sec": dt7a, "detail": f"calls={[c['tool_name'] for c in calls7a]}"})

        cands7b, _, calls7b, dt7b = _run_phase1(
            [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": TINY_B64}}, {"type": "text", "text": "What object is shown in this picture?"}]}],
            has_img=True,
        )
        ok7b = len(cands7b) == 0 and len(calls7b) == 0
        results.append({"name": "7b_attached_photo_vision_no_cutout", "ok": ok7b, "sec": dt7b, "detail": "skips cutout cleanly"})

        # 8. Open MCP cross-category auto selection (PyPI package in unified chat + weather)
        cands8a, p1_8a, calls8a, dt8a = _run_phase1([{"role": "user", "content": "Look up the latest version of fastapi on PyPI."}])
        ok8a = any(c["tool_name"] == "package_registry_lookup" for c in calls8a)
        results.append({"name": "8a_open_mcp_pypi_cross_category", "ok": ok8a, "sec": dt8a, "detail": f"calls={[c['tool_name'] for c in calls8a]} | raw={p1_8a[:100]}"})

        cands8b, p1_8b, calls8b, dt8b = _run_phase1([{"role": "user", "content": "What is the current weather in Chicago today?"}])
        ok8b = any(c["tool_name"] in ("realtime_earth_weather", "get_weather_summary") for c in calls8b)
        results.append({"name": "8b_open_mcp_weather_auto_select", "ok": ok8b, "sec": dt8b, "detail": f"calls={[c['tool_name'] for c in calls8b]}"})

        # 9. Continuous mixed multi-turn context (SVG -> Code follow-up on that design -> Chat follow-up)
        t0 = time.perf_counter()
        conv = [
            {"role": "user", "content": "Create a sleek emerald hexagon SVG badge labeled SYMON."},
            {"role": "assistant", "content": svg_src or "```svg\n<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 256 256\"><polygon points=\"128,20 220,74 220,182 128,236 36,182 36,74\" fill=\"#171715\" stroke=\"#2dbe60\" stroke-width=\"8\"/></svg>\n```"},
            {"role": "user", "content": "Now write a tiny Python function `render_badge_svg(stroke_hex: str) -> str` that generates that same SVG hexagon with configurable stroke color."},
        ]
        r9 = cpp_chat_completion({"messages": conv, "stream": False})
        txt9 = ((r9.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        py9 = _extract_code_block(txt9, "python")
        ok9 = "def render_badge_svg" in py9 and ("polygon" in py9 or "<svg" in py9 or "256" in py9)
        if ok9:
            try:
                ast.parse(py9)
            except SyntaxError:
                ok9 = False
        results.append({"name": "9_mixed_multiturn_svg_to_python", "ok": ok9, "sec": round(time.perf_counter() - t0, 2), "detail": f"py_chars={len(py9)}"})

        passed = sum(1 for r in results if r["ok"])
        return {"ok": passed == len(results), "passed": passed, "total": len(results), "results": results}
    finally:
        try:
            get_stdio_engine().shutdown()
        except Exception:
            pass
        tmp.cleanup()


if __name__ == "__main__":
    summary = run_eval()
    if "--json" in sys.argv:
        print(json.dumps(summary, indent=2))
    else:
        for r in summary["results"]:
            print(f"[{'PASS' if r['ok'] else 'FAIL'}] {r['name']} ({r['sec']}s) — {r['detail']}")
        print(f"\nTOTAL: {summary['passed']}/{summary['total']} passed")
    sys.exit(0 if summary["ok"] else 1)
