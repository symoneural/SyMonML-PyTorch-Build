#!/usr/bin/env python3
"""
Generate the updated single-page A2 Landscape engineering brief PDF:
  training/docs/Symon_Model_Roadmap_and_Repo_Plan.pdf

Reflects the verified SYMON host baseline, live commit state, real Python/CUDA
dependencies, hub-and-spoke shared-checkpoint reuse strategy, and revised speed
& VRAM assessments across all 10 Symon model tracks.

Usage:
  .venv/bin/python training/docs/build_brief_pdf.py
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
OUT_PDF = DOCS_DIR / "Symon_Model_Roadmap_and_Repo_Plan.pdf"


def _find_chromium() -> str:
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("Chromium/Chrome binary is required to render A2 PDF.")


MODELS = [
    {
        "num": "1",
        "name": "Symon-0.5B-Nano",
        "sub": "(Edge Dense)",
        "ref": "SmolLM2-360M-Instruct",
        "href": "https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct",
        "state": "engine_ready (distill harness; needs real corpus loader)",
        "type": "Dense causal LM (edge chat tier)",
        "sources": "FineWeb-Edu + DCLM + The Stack + SmolTalk + 14B teacher traces",
        "corpus": "Scratch: 4T-36T tok; Local adapt: 50k-300k curated SFT/DPO rows",
        "twist": "Deeper/wider GQA, better init (BF16 native on 5070 Ti)",
        "ctx": "8k-32k RoPE",
        "sft": "1M+ synth / distilled chat + code SFT",
        "rl": "DPO / online preference",
        "serve": "< 1 GB (BF16 or Q8)",
        "train_fit": "Full BF16 SFT/DPO or scratch tests (~20k+ tok/s); easy fit",
        "reuse": "Receives distilled traces DOWN from 14B-Coder/Core",
        "pdf_time": "Scratch: days (64xH100) | 5070 Ti adapt: <1 day",
        "new_time": "~3-8 hrs SFT/DPO from 360M-0.5B open base",
        "verdict": ("FASTER", "ok"),
        "disk": "~0.7-1.2 GB BF16 / ~250-450 MB Q4_K_M",
        "col_cls": "",
    },
    {
        "num": "2",
        "name": "Symon-2B-Bit",
        "sub": "(1.58-bit Ternary)",
        "ref": "bitnet-b1.58-2B-4T",
        "href": "https://huggingface.co/microsoft/bitnet-b1.58-2B-4T",
        "state": "engine_ready (ternary Python sim; bitnet.cpp missing)",
        "type": "Ternary {-1, 0, +1} BitLinear weights",
        "sources": "DCLM / FineWeb-Edu + curated math/synth text + SFT/DPO pairs",
        "corpus": "Scratch: 4T tok QAT; Local adapt: QAT/DPO pairs",
        "twist": "Custom ternary BitLinear STE + bitnet.cpp kernels",
        "ctx": "4k lightweight KV",
        "sft": "1.58-bit QAT-aware SFT + DPO",
        "rl": "DPO preference tuning",
        "serve": "< 1 GB (1.58-bit; needs bitnet runtime)",
        "train_fit": "Fits <8 GB VRAM, but lacks fused ternary CUDA kernels today",
        "reuse": "Isolated ternary math; distills from 14B traces only",
        "pdf_time": "Scratch: 1-2 wks (128xH100) | 5070 Ti: ~1-2 days",
        "new_time": "~6-18 hrs adapt AFTER BitNet runtime & kernel setup",
        "verdict": ("SETUP GATED", "warn"),
        "disk": "~4.0 GB BF16 / ~400-600 MB 1.58-bit",
        "col_cls": "",
    },
    {
        "num": "3",
        "name": "Symon-14B-Core",
        "sub": "(Mid Dense Trunk)",
        "ref": "Qwen3-14B",
        "href": "https://huggingface.co/Qwen/Qwen3-14B",
        "state": "engine_ready (needs peft/bitsandbytes/unsloth + 14B base)",
        "type": "Dense generalist flagship trunk",
        "sources": "Web crawl + STEM + multilingual + general SFT/DPO",
        "corpus": "Scratch: 15T-36T tok; Local: 50k-150k generalist QLoRA",
        "twist": "Large 14B dense stack (recommend shared trunk w/ Cols 4 & 5)",
        "ctx": "32k-128k YaRN",
        "sft": "Packed 2k-4k multi-domain QLoRA SFT",
        "rl": "DPO + rubric RL",
        "serve": "~9-11 GB (Q4_K_M + dynamic LoRA)",
        "train_fit": "4-bit QLoRA (~11-13 GB VRAM); AMD compute strongly advised",
        "reuse": "HUB TRUNK: ~9 GB Q4/NF4 base shared by Coder & Think LoRAs",
        "pdf_time": "Scratch: 1-2 mo (1k+xH100) | 5070 Ti QLoRA: hrs-2 days",
        "new_time": "~4-10 hrs packed 4-bit QLoRA (~1.8-3.5k tok/s w/ Unsloth)",
        "verdict": ("FASTER (TRUNK)", "ok"),
        "disk": "~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M (+~150 MB LoRA)",
        "col_cls": "",
    },
    {
        "num": "4",
        "name": "Symon-14B-Think",
        "sub": "(CoT Reasoner)",
        "ref": "DeepSeek-R1-Distill-Qwen-14B",
        "href": "https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
        "state": "engine_ready (synth GRPO harness; needs trl + verifier data)",
        "type": "Explicit <think> reasoning LM",
        "sources": "Shared 14B base + verified <think> math/code traces + R1 distill",
        "corpus": "Inherits 14B base; SFT on verified CoT + unit-test GRPO prompts",
        "twist": "Multi-rollout GRPO (4-8 gens/step) is decode-bottlenecked",
        "ctx": "32k-128k long CoT",
        "sft": "Distilled verified <think> traces first (fast SFT)",
        "rl": "GRPO on math/code verifiers",
        "serve": "~9-11 GB (Q4_K_M)",
        "train_fit": "4-bit QLoRA + vLLM/local GRPO (~12-14.5 GB; AMD compute req.)",
        "reuse": "ADAPTER/CONTINUE: branch on 14B-Core or 14B-Coder (~150 MB)",
        "pdf_time": "From 14B base: ~days on 8-64x H100 (local time unstated)",
        "new_time": "~2-6 hrs distilled <think> SFT; ~1-3 days if online GRPO",
        "verdict": ("SLOWER GRPO", "warn"),
        "disk": "~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M (shared if 14B unified)",
        "col_cls": "",
    },
    {
        "num": "5",
        "name": "Symon-14B-Coder",
        "sub": "(Code & FIM · NEXT)",
        "ref": "Qwen2.5-Coder-14B-Instruct",
        "href": "https://huggingface.co/Qwen/Qwen2.5-Coder-14B-Instruct",
        "state": "NEXT TARGET (needs peft/bnb/trl/unsloth + FIM/repo loader)",
        "type": "Code completion (FIM) & repo debugging agent",
        "sources": "OSS repos (FIM spans), git commits, stack traces, unit tests",
        "corpus": "Scratch: 5.5T+ tok; Local: 50k-150k FIM/repo QLoRA pairs",
        "twist": "Fill-in-Middle (<fim_prefix/middle/suffix>) + test-verified traces",
        "ctx": "32k-128k repo-wide (2k-4k train chunks)",
        "sft": "Synthetic AST + pytest/debug trajectory SFT",
        "rl": "Short unit-test pass/fail DPO / RL",
        "serve": "~9-11 GB (Q4_K_M)",
        "train_fit": "4-bit QLoRA (~11-13 GB VRAM); AMD compute frees ~1.3+ GiB",
        "reuse": "Shares unified 14B trunk & emits verified code traces for Nano",
        "pdf_time": "Scratch: 2-4 wks (512+xH100) | 5070 Ti QLoRA: hrs-2 days",
        "new_time": "~4-12 hrs focused FIM/repo QLoRA (+2-4 hrs unit-test DPO)",
        "verdict": ("FASTER · PRIORITY", "focus"),
        "disk": "~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M (~150 MB LoRA)",
        "col_cls": "col-focus",
    },
    {
        "num": "6",
        "name": "Symon-21B-A3.6B-Pro",
        "sub": "(MoE + RLVR)",
        "ref": "gpt-oss-20b",
        "href": "https://huggingface.co/openai/gpt-oss-20b",
        "state": "engine_ready (needs Unsloth/MXFP4/triton kernels & tight VRAM)",
        "type": "21B sparse MoE (32 experts, top-4 / ~3.6B active)",
        "sources": "STEM/web docs + multi-channel analysis/final + tool traces",
        "corpus": "Trillions tok scratch; Local: sparse adapter SFT/RL",
        "twist": "Router load-balance + MXFP4 weights",
        "ctx": "128k Context Parallel (short 1k-2k on 16 GB)",
        "sft": "Multi-channel (analysis + tool + final)",
        "rl": "GRPO / RLVR + effort control",
        "serve": "~13-16 GB (MXFP4/Q4 — near 16.3 GB ceiling)",
        "train_fit": "Extreme squeeze on 16.3 GB; paged/CPU offload slows 3-6x",
        "reuse": "MoE router/expert weights do not cross-load with dense 14B",
        "pdf_time": "Scratch: wks (1k+xH100) | 5070 Ti Unsloth GRPO: ~1-3 days",
        "new_time": "~3-7 days on 1x 5070 Ti (offload/OOM-bound for GRPO)",
        "verdict": ("SLOWER / TIGHT", "risk"),
        "disk": "~42 GB BF16 / ~11.3-13.8 GB MXFP4/Q4 (34% of free NVMe)",
        "col_cls": "",
    },
    {
        "num": "7",
        "name": "Symon-8B-Flow",
        "sub": "(Mamba-2 Hybrid)",
        "ref": "Nemotron-H-8B-Base-8K",
        "href": "https://huggingface.co/nvidia/Nemotron-H-8B-Base-8K",
        "state": "engine_ready (needs mamba_ssm + causal_conv1d on sm_120)",
        "type": "Mamba-2 SSM + selective attention layers",
        "sources": "Long-document web/book/code streams (128k+) + tool sets",
        "corpus": "Trillions tok scratch; Local: 8B QLoRA long-doc adapt",
        "twist": "Near-flat KV memory at ultra-long context",
        "ctx": "128k+ constant-state SSM",
        "sft": "Long-doc synthesis + tool SFT",
        "rl": "ProRL / preference tuning",
        "serve": "~5-8 GB (Q4/FP8)",
        "train_fit": "~8-10 GB QLoRA once mamba_ssm compiles on Blackwell CUDA",
        "reuse": "SSM blocks incompatible w/ Transformer weights; prompt/eval shared",
        "pdf_time": "Scratch: 1-3 wks (256+xH100) | 5070 Ti QLoRA: hrs-1 day",
        "new_time": "~3-10 hrs QLoRA ONCE mamba_ssm sm_120 build succeeds",
        "verdict": ("BUILD BOTTLENECK", "warn"),
        "disk": "~16 GB BF16 / ~4.8-5.5 GB Q4_K_M",
        "col_cls": "",
    },
    {
        "num": "8",
        "name": "Symon-12B-Vision",
        "sub": "(Vision-Lang)",
        "ref": "gemma-3-12b-it",
        "href": "https://huggingface.co/google/gemma-3-12b-it",
        "state": "engine_ready (needs SigLIP + VLM QLoRA + mmproj export)",
        "type": "Text + Image multimodal (dense + vision tower)",
        "sources": "Web text + alt-text image pairs, OCR docs, charts, UI screenshots",
        "corpus": "Text + image-text pairs; pre-extract vision features into 94 GB RAM",
        "twist": "SigLIP vision encoder + interleaved sliding attention",
        "ctx": "128k interleaved attn",
        "sft": "VQA / OCR / UI grounding SFT",
        "rl": "Multimodal RLHF",
        "serve": "~8-10 GB (Q4_K_M + mmproj)",
        "train_fit": "~13-15.5 GB VRAM freezing vision tower; AMD compute required",
        "reuse": "Vision projector stays paired w/ gemma-3 12B weights",
        "pdf_time": "Scratch: 2-4 wks (512+xH100) | 5070 Ti VLM-LoRA: hrs-2 days",
        "new_time": "~8-24 hrs frozen-tower Vision-LoRA (image res capped)",
        "verdict": ("MATCHES / TIGHT", "warn"),
        "disk": "~24.4 GB BF16 / ~6.8-7.5 GB Q4_K_M + mmproj",
        "col_cls": "",
    },
    {
        "num": "9",
        "name": "Symon-7B-Omni",
        "sub": "(Voice + Vision)",
        "ref": "Qwen2.5-Omni-7B",
        "href": "https://huggingface.co/Qwen/Qwen2.5-Omni-7B",
        "state": "engine_ready (audio/vision scaffold; needs multimodal adapters)",
        "type": "Dual Thinker-Talker (Text + Image + Audio-in/out)",
        "sources": "Text + ASR/speech audio + video/image pairs + speech transcripts",
        "corpus": "Multimodal pairs; pre-cache mel/vision features in 94 GB RAM",
        "twist": "Dual Thinker-Talker + TMRoPE temporal alignment",
        "ctx": "Multimodal temporal sync",
        "sft": "Multi-turn speech + vision SFT",
        "rl": "Audio prosody + helpfulness RL",
        "serve": "~7-10 GB (Q4/AWQ + audio)",
        "train_fit": "~9-12 GB adapter QLoRA; CPU RAM pre-extraction avoids stalls",
        "reuse": "Audio/vision adapters tied to Omni-7B Thinker-Talker",
        "pdf_time": "Scratch: 2-4 wks (256+xH100) | 5070 Ti adapter: ~1-3 days",
        "new_time": "~6-16 hrs adapter SFT w/ RAM feature pre-caching",
        "verdict": ("FASTER W/ CACHE", "ok"),
        "disk": "~15-22 GB BF16 / ~5.5-7.5 GB Q4/AWQ",
        "col_cls": "",
    },
    {
        "num": "10",
        "name": "Symon-322M-Instruct",
        "sub": "(LIVE · :9200)",
        "ref": "First-party 322M (local)",
        "href": "",
        "state": "ACTIVE LOCAL — 36k Base + Step-3040 SFT Q8_0 serving SymonChat",
        "type": "Compact dense causal LM (RoPE + GQA + SwiGLU + QK-Norm)",
        "sources": "FineWeb-Edu 4.70B tok (36k steps) + oasst2/aya Chat SFT (24,384/1,277)",
        "corpus": "DONE: 4.70B pretrain (val 2.908) + 37.5M SFT tok (best val 1.968)",
        "twist": "Zero external dependencies; native User:/Assistant: stop guard",
        "ctx": "1k active (4k lab staged)",
        "sft": "Step-3040 SFT exported HF+GGUF; ready for code/DPO iteration",
        "rl": "DPO ready in symon-322m-instruct/align/",
        "serve": "328 MiB Q8_0 GGUF CPU (:9200)",
        "train_fit": "30,593 tok/s pretrain (13.66 GB); 8.1-11.3k tok/s SFT (8.68 GB)",
        "reuse": "FIRST-PARTY BASE: 36k best.pt branches to mini coder/DPO in hrs",
        "pdf_time": "~2 days scratch (~36-45h base + ~2h SFT)",
        "new_time": "Base+SFT DONE; next DPO/specialist tune takes ~1-4 hrs",
        "verdict": ("LIVE · INCREMENTS HRS", "live"),
        "disk": "713 MB BF16 best.pt / 328 MiB Q8_0 GGUF (3.6 GB w/ AdamW)",
        "col_cls": "col-live",
    },
]


def _render_html() -> str:
    cols_header = "\n".join(
        f'<th class="mcol {m["col_cls"]}">'
        f'<div class="m-num">{m["num"]}. {m["name"]}</div>'
        f'<div class="m-sub">{m["sub"]}</div>'
        f"</th>"
        for m in MODELS
    )

    def row(label: str, fn, *, cls: str = "") -> str:
        cells = []
        for m in MODELS:
            val = fn(m)
            ccls = m["col_cls"]
            if cls:
                ccls = f"{ccls} {cls}".strip()
            cells.append(f'<td class="{ccls}">{val}</td>')
        return f'<tr><th class="rlabel">{label}</th>' + "".join(cells) + "</tr>"

    def ref_cell(m: dict) -> str:
        if m["href"]:
            return f'<a href="{m["href"]}">{m["ref"]}</a>'
        return f"<span>{m['ref']}</span>"

    def verdict_cell(m: dict) -> str:
        txt, tone = m["verdict"]
        return f'<span class="vbadge {tone}">{txt}</span>'

    rows_html = "\n".join(
        [
            row("Closest Reference Tier", ref_cell, cls="mono-sm"),
            row("Repo Status Today", lambda m: f"<strong>{m['state']}</strong>"),
            row("Core Model Type", lambda m: m["type"]),
            row("Training Sources<br>(Datasets, Docs, Traces)", lambda m: m["sources"]),
            row("Corpus / Scale Mode", lambda m: m["corpus"]),
            row("Architecture &amp; Strategy", lambda m: m["twist"]),
            row("Context Stage", lambda m: m["ctx"]),
            row("SFT / Data Style", lambda m: m["sft"]),
            row("Post-Train RL", lambda m: m["rl"]),
            row("5070 Ti Serve Fit", lambda m: f"<strong>{m['serve']}</strong>"),
            row("Trainability on SYMON<br>(5070 Ti 16.3 GiB)", lambda m: m["train_fit"]),
            row("Multi-Model Checkpoint<br>Reuse Plan", lambda m: f"<strong>{m['reuse']}</strong>"),
            row("Original PDF Est. Time<br>(on 5070 Ti)", lambda m: m["pdf_time"]),
            row("Updated Assessed Time<br>(After Setup on SYMON)", lambda m: f"<strong>{m['new_time']}</strong>"),
            row("Assessment vs. PDF", verdict_cell),
            row("Est. Disk &amp; NVMe Note<br>(124.7 GiB Free Today)", lambda m: m["disk"]),
        ]
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Symon Model Roadmap and Repo Plan (Updated Dec 10, 2026)</title>
<style>
  @page {{
    size: 594mm 420mm;
    margin: 9mm 10mm 8mm 10mm;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    font-family: "DejaVu Sans", "Cantarell", Arial, sans-serif;
    color: #16181d;
    background: #ffffff;
    font-size: 7.45pt;
    line-height: 1.24;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }}
  .sheet {{
    width: 100%;
  }}
  .hdr {{
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    border-bottom: 2.2pt solid #16181d;
    padding-bottom: 4.5mm;
    margin-bottom: 4mm;
  }}
  .kicker {{
    font-size: 7.2pt;
    font-weight: 700;
    letter-spacing: 0.08em;
    color: #0b6966;
    text-transform: uppercase;
    margin-bottom: 1.5mm;
  }}
  h1 {{
    font-family: "Bitstream Charter", "DejaVu Serif", Georgia, serif;
    font-size: 23pt;
    line-height: 1.05;
    font-weight: 700;
    color: #111317;
    margin-bottom: 1.2mm;
  }}
  .subtitle {{
    font-size: 8.6pt;
    color: #3a404a;
  }}
  .pill-top {{
    border: 1.3pt solid #0b6966;
    background: #eef8f7;
    color: #0b6966;
    font-weight: 700;
    font-size: 7.6pt;
    letter-spacing: 0.06em;
    padding: 2mm 4mm;
    text-transform: uppercase;
    white-space: nowrap;
  }}
  .top-cards {{
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 6mm;
    margin-bottom: 4.2mm;
  }}
  .card3 {{
    border-left: 1.5pt solid #d0d6de;
    padding-left: 3.5mm;
  }}
  .card3:first-child {{
    border-left: none;
    padding-left: 0;
  }}
  .card3 h2 {{
    font-size: 9pt;
    font-weight: 700;
    color: #111317;
    margin-bottom: 1.4mm;
  }}
  .card3 p {{
    margin-bottom: 1.3mm;
    font-size: 7.4pt;
    line-height: 1.26;
    color: #262b33;
  }}
  .sec-bar {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-bottom: 2mm;
  }}
  .sec-bar h2 {{
    font-size: 8.5pt;
    font-weight: 700;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: #16181d;
  }}
  .sec-note {{
    font-size: 7.2pt;
    color: #4f5763;
  }}
  table.matrix {{
    width: 100%;
    border-collapse: collapse;
    table-layout: fixed;
    margin-bottom: 4.2mm;
  }}
  table.matrix th, table.matrix td {{
    border: 0.65pt solid #c8cfd8;
    padding: 1.45mm 1.8mm;
    vertical-align: top;
    text-align: left;
    word-wrap: break-word;
    overflow-wrap: anywhere;
  }}
  table.matrix thead th {{
    background: #1d2530;
    color: #ffffff;
    border-color: #1d2530;
    padding: 1.8mm 1.8mm;
  }}
  table.matrix thead th.rhead {{
    width: 8.8%;
    font-size: 7.1pt;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }}
  table.matrix thead th.mcol {{
    width: 9.12%;
  }}
  table.matrix thead th.col-focus {{
    background: #0b6966;
    border-color: #0b6966;
  }}
  table.matrix thead th.col-live {{
    background: #154f7a;
    border-color: #154f7a;
  }}
  .m-num {{
    font-size: 7.5pt;
    font-weight: 700;
    line-height: 1.15;
  }}
  .m-sub {{
    font-size: 6.7pt;
    opacity: 0.88;
    margin-top: 0.4mm;
  }}
  th.rlabel {{
    background: #f2f5f8;
    font-weight: 700;
    font-size: 7pt;
    color: #1d2530;
  }}
  tbody td {{
    font-size: 6.9pt;
    line-height: 1.2;
    color: #1e232a;
  }}
  tbody tr:nth-child(even) td {{
    background: #fafbfc;
  }}
  tbody td.col-focus {{
    background: #f0faf8 !important;
    border-left: 1.1pt solid #0b6966;
    border-right: 1.1pt solid #0b6966;
  }}
  tbody td.col-live {{
    background: #f1f6fb !important;
    border-left: 1.1pt solid #154f7a;
    border-right: 1.1pt solid #154f7a;
  }}
  td.mono-sm, td.mono-sm a {{
    font-family: "DejaVu Sans Mono", monospace;
    font-size: 6.35pt;
    color: #0b5a8a;
    text-decoration: none;
  }}
  .vbadge {{
    display: inline-block;
    font-size: 6.35pt;
    font-weight: 700;
    padding: 0.5mm 1.3mm;
    border-radius: 2pt;
    letter-spacing: 0.03em;
    border: 0.7pt solid transparent;
  }}
  .vbadge.ok {{ background: #e8f7ee; color: #0e6537; border-color: #8fd1ab; }}
  .vbadge.focus {{ background: #0b6966; color: #ffffff; border-color: #0b6966; }}
  .vbadge.live {{ background: #154f7a; color: #ffffff; border-color: #154f7a; }}
  .vbadge.warn {{ background: #fff6e0; color: #8a5100; border-color: #e4bd68; }}
  .vbadge.risk {{ background: #fdecec; color: #9c1f1f; border-color: #e29999; }}
  .bot-title {{
    font-size: 8.5pt;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 2.2mm;
    color: #111317;
  }}
  .bot-cards {{
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 4.5mm;
    margin-bottom: 3mm;
  }}
  .box {{
    border: 0.75pt solid #c8cfd8;
    background: #f8fafc;
    padding: 2.6mm 3.2mm;
  }}
  .box h3 {{
    font-size: 8.1pt;
    font-weight: 700;
    color: #111317;
    margin-bottom: 1.4mm;
  }}
  .box p {{
    font-size: 7.1pt;
    line-height: 1.24;
    margin-bottom: 1.1mm;
    color: #252a32;
  }}
  .box p:last-child {{ margin-bottom: 0; }}
  code {{
    font-family: "DejaVu Sans Mono", monospace;
    font-size: 6.6pt;
    background: #edf1f6;
    padding: 0.1mm 0.7mm;
    border-radius: 1.5pt;
  }}
  .ftr {{
    display: flex;
    justify-content: space-between;
    border-top: 0.9pt solid #8a94a2;
    padding-top: 1.8mm;
    font-size: 6.9pt;
    color: #4f5763;
  }}
  .ftr strong {{ color: #16181d; }}
</style>
</head>
<body>
<div class="sheet">
  <div class="hdr">
    <div>
      <div class="kicker">First-Party Symon / Engineering Assessment &amp; Roadmap Update · Dec 10, 2026</div>
      <h1>Symon model roadmap and repo plan</h1>
      <div class="subtitle">All 10 models re-audited on SYMON (i9-10900KF · 94 GiB RAM · 124.7 GiB free NVMe · RTX 5070 Ti 16,303 MiB sm_120) · Verified repo commit <strong>f774521</strong>.</div>
    </div>
    <div class="pill-top">322M SFT Live · 9 Engine_Ready · Hub-and-Spoke 14B Plan</div>
  </div>

  <div class="top-cards">
    <div class="card3">
      <h2>01 Current repo &amp; live stack (commit f774521)</h2>
      <p><strong>Git synced with <code>origin/main</code>:</strong> Legacy <code>SymonTraining/learn_by_*</code> is replaced by flat <code>training/symon-*</code> folders &amp; 4 engines (<code>transformer_torch</code>, <code>bitnet_158</code>, <code>hybrid_mamba</code>, <code>multimodal_omni</code>). Legacy portal HTML/JS/<code>server.py</code> deleted; React+Flask+Waitress+Caddy serve live on <code>:8000</code>.</p>
      <p><strong>Live 322M upgrade &amp; tests:</strong> <code>llama-server :9200</code> upgraded to <code>sft_chat_322m_hf_q8_0.gguf</code> (Step-3040 export). <code>make test</code> green (<strong>12/12</strong> training, <strong>7/7</strong> stack, <strong>94/94</strong> unit, <strong>23/23</strong> preflight). MinIO S3 <strong>32/32</strong> SHA-256 verified (<code>44.54 GiB</code>); <code>rclone symoncloud</code> mirror configured (<code>24.454 GiB</code> dry-run).</p>
    </div>
    <div class="card3">
      <h2>02 Checkpoint reuse across multiple models</h2>
      <p><strong>Shared 14B Trunk (Cols 3, 4, 5):</strong> Instead of maintaining three isolated ~28–30 GB BF16 checkpoints, standardize <code>symon-14b-core</code>, <code>symon-14b-coder</code>, and <code>symon-14b-think</code> on <strong>one shared open 14B base</strong> (~9 GB 4-bit NF4/Q4_K_M). Specialized branches train compact <strong>~50–300 MB LoRA adapters</strong> or continue Core &rarr; Coder &rarr; Think.</p>
      <p><strong>322M trunk &amp; cross-size distillation:</strong> Local <code>36k best.pt</code> (4.70B tok FineWeb, 713 MB) + Step-3040 SFT branch mini variants immediately. Incompatible shapes/kernels (322M, 2B BitNet, 8B Mamba-2, 21B MoE, 12B Vision, 7B Omni) reuse capabilities via <strong>synthetic verified trace distillation</strong>, not weight loading.</p>
    </div>
    <div class="card3">
      <h2>03 Verified hardware &amp; before launching Coder</h2>
      <p><strong>Measured GPU &amp; VRAM headroom:</strong> 322M hit <strong>30,593 tok/s</strong> BF16 pretrain (13.66 GB) &amp; <strong>8.1–11.3k tok/s</strong> SFT (8.68 GB). X11 currently uses <code>1,637 MiB</code> on NVIDIA (<code>14,275 MiB</code> free); switching to AMD display (<code>gpu_compute_mode.sh compute --restart</code>) reclaims display VRAM (<code>~15.6+ GiB</code> free) — closes current GUI session cleanly.</p>
      <p><strong>Missing packages &amp; trainer step needed:</strong> Current <code>train_model_track.py</code> runs synthetic <code>_mini_cfg()</code> checks only. <code>.venv</code> has <code>torch 2.15</code>, <code>triton 3.9</code>, <code>transformers 5.27</code>, <code>datasets 5.2</code>, but <strong>lacks <code>accelerate</code>, <code>peft</code>, <code>bitsandbytes</code>, <code>trl</code>, <code>unsloth</code>, <code>flash_attn</code>, <code>mamba_ssm</code>, <code>causal_conv1d</code>, <code>einops</code></strong>. Stage QLoRA deps + real FIM/repo loader before launching Coder.</p>
    </div>
  </div>

  <div class="sec-bar">
    <h2>Model Comparison — Updated SYMON Assessment (RTX 5070 Ti 16.3 GiB)</h2>
    <span class="sec-note">Original PDF times re-verified against Blackwell sm_120 hardware, AMD-only VRAM headroom, 94 GiB RAM, and 124.7 GiB free NVMe. Col 5 highlighted as next target; Col 10 live.</span>
  </div>

  <table class="matrix">
    <thead>
      <tr>
        <th class="rhead">Workflow Dimension</th>
        {cols_header}
      </tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>

  <div class="bot-title">Implemented Repo &amp; Commissioning Path to Symon-14B-Coder</div>
  <div class="bot-cards">
    <div class="box">
      <h3>Implemented shallow layout (no drift across 10 models)</h3>
      <p><strong>Platform shared once:</strong> <code>portal/</code> (React+Vite UI &amp; Flask proxy <code>:8000</code>), <code>engine/</code> (FastAPI <code>:9100</code>, C++ <code>:9200</code>, MinIO <code>:9000</code>, live <code>inputs/</code> &amp; <code>outputs/</code>), <code>bridges/</code> (<code>mcp-inputs/</code> vs <code>mcp-outputs/ :9300</code>), <code>scripts/</code>, <code>systemd/</code>, and <code>tests/</code>.</p>
      <p><strong>Model-first training:</strong> Four engines under <code>training/engines/</code> serve ten isolated folders under <code>training/symon-&lt;name&gt;/</code> plus per-model runbooks in <code>docs/symon-*.md</code> and ops in <code>scripts/symon-*/01..05.sh</code>.</p>
    </div>
    <div class="box">
      <h3>Storage budget (124.7 GiB NVMe + MinIO + Cloud)</h3>
      <p><strong>Git (<code>~50 KB/recipe</code>):</strong> Tracks code, <code>recipe.json</code>, docs, frozen manifests, and eval suites; <code>.gitignore</code> blocks <code>.pt</code>, <code>.safetensors</code>, <code>.gguf</code>, <code>.bin</code>, and secrets.</p>
      <p><strong>One active 14B base rule:</strong> Keep only the currently commissioned base model locally (~9–29 GB) plus compact LoRA adapters (~150 MB). Push checkpoints via <code>make sync-push</code> to MinIO (<code>symon-model-training/</code>) and offload cold BF16 bases with <code>make sync-cloud</code> (<code>symoncloud:</code>).</p>
    </div>
    <div class="box">
      <h3>Exact launch sequence for unattended 14B-Coder</h3>
      <p><strong>Step 1 (While GUI open):</strong> Install <code>accelerate</code>, <code>peft</code>, <code>bitsandbytes</code>, <code>trl</code>, <code>unsloth</code> into <code>.venv</code>, wire shared-trunk 14B QLoRA + FIM/repo dataset loader into <code>train_model_track.py</code>, and add auto-resume + MinIO checkpoint watchdog. Verify 100-step smoke test on CUDA.</p>
      <p><strong>Step 2 (Switch &amp; run):</strong> Run <code>sudo bash scripts/gpu_compute_mode.sh compute --restart</code> (TTY rollback: <code>normal --restart</code>), log back in on AMD (~15.6 GiB VRAM free), launch detached Coder training (4–12 hrs), export GGUF/LoRA, verify, then flip Enable in <code>/administration/models/</code>.</p>
    </div>
  </div>

  <div class="ftr">
    <span><strong>SYMONSTACK / UPDATED SINGLE-PAGE BRIEF</strong> · Verified hardware timings replace earlier rough cluster estimates. Non-322M production runs remain gated on QLoRA/kernel dependency installation &amp; held-out eval clearance.</span>
    <span><strong>A2 LANDSCAPE | COMMIT F774521 | DEC 10, 2026</strong></span>
  </div>
</div>
</body>
</html>
"""


def main() -> None:
    chromium = _find_chromium()
    OUT_PDF.parent.mkdir(parents=True, exist_ok=True)
    html_str = _render_html()
    with tempfile.TemporaryDirectory(prefix="symon-brief-") as td:
        td_path = Path(td)
        html_path = td_path / "brief.html"
        profile_dir = td_path / "profile"
        profile_dir.mkdir()
        html_path.write_text(html_str, encoding="utf-8")
        cmd = [
            chromium,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dbus",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-pdf-header-footer",
            f"--user-data-dir={profile_dir}",
            f"--print-to-pdf={OUT_PDF}",
            html_path.as_uri(),
        ]
        import os
        clean_env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        res = subprocess.run(cmd, env=clean_env, capture_output=True, text=True, timeout=60)
        if res.returncode != 0 or not OUT_PDF.is_file():
            raise RuntimeError(f"Chromium PDF render failed:\n{res.stdout}\n{res.stderr}")
    info = subprocess.run(["pdfinfo", str(OUT_PDF)], capture_output=True, text=True, check=True).stdout
    print(f"Generated {OUT_PDF} ({OUT_PDF.stat().st_size} bytes)")
    for line in info.splitlines():
        if line.startswith(("Pages:", "Page size:", "File size:")):
            print(" ", line)
    assert "Pages:           1" in info or "Pages:          1" in info or "Pages: 1" in " ".join(info.split()), (
        f"Expected 1 page A2 PDF, got:\n{info}"
    )


if __name__ == "__main__":
    main()
