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
ICLOUD_PDF = Path("/home/google/icloud/Symon_Model_Roadmap_and_Repo_Plan.pdf")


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
        "ref": "Symon-0.5B Dense GQA",
        "href": "",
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
        "new_time": "~1-3 days pure scratch pretrain+SFT/DPO on 1x RTX 5070 Ti",
        "verdict": ("FASTER", "ok"),
        "disk": "~0.7-1.2 GB BF16 / ~250-450 MB Q4_K_M",
        "col_cls": "",
    },
    {
        "num": "2",
        "name": "Symon-2B-Bit",
        "sub": "(1.58-bit Ternary)",
        "ref": "Symon-2B 1.58-Bit Ternary",
        "href": "",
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
        "ref": "Symon-14B Flagship Dense",
        "href": "",
        "state": "engine_ready (reserved for multi-GPU first-party cluster trunk)",
        "type": "Dense generalist flagship trunk",
        "sources": "Web crawl + STEM + multilingual + general SFT/DPO",
        "corpus": "Scratch: 15T-36T tok; Local: Symon-trained trunk adapter SFT",
        "twist": "Large 14B dense stack (100% first-party scratch trunk w/ Cols 4 & 5)",
        "ctx": "32k-128k YaRN",
        "sft": "Packed 2k-4k multi-domain SFT on Symon trunk",
        "rl": "DPO + rubric RL",
        "serve": "~9-11 GB (Q4_K_M + dynamic LoRA)",
        "train_fit": "Scratch requires H100 cluster (5070 Ti serves Q4 or adapts Symon trunk)",
        "reuse": "CLUSTER TRUNK: shared by Symon-14B-Coder & Think once cluster-pretrained",
        "pdf_time": "Scratch: 1-2 mo (512-2048x H100, zero external weights)",
        "new_time": "Deferred to cluster phase (5070 Ti focuses on <=1B scratch + Imager)",
        "verdict": ("FASTER (TRUNK)", "ok"),
        "disk": "~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M (+~150 MB LoRA)",
        "col_cls": "",
    },
    {
        "num": "4",
        "name": "Symon-14B-Think",
        "sub": "(CoT Reasoner)",
        "ref": "Symon-14B CoT GRPO",
        "href": "",
        "state": "engine_ready (cluster 14B trunk GRPO; local prototypes on Symon-322M/0.5B)",
        "type": "Explicit <think> reasoning LM",
        "sources": "Symon 14B trunk + verified <think> math/code traces + synthetic distill",
        "corpus": "Inherits 14B base; SFT on verified CoT + unit-test GRPO prompts",
        "twist": "Multi-rollout GRPO (4-8 gens/step) is decode-bottlenecked",
        "ctx": "32k-128k long CoT",
        "sft": "Distilled verified <think> traces first (fast SFT)",
        "rl": "GRPO on math/code verifiers",
        "serve": "~9-11 GB (Q4_K_M)",
        "train_fit": "Cluster GRPO on Symon-14B trunk (<=1B prototypes on 5070 Ti)",
        "reuse": "ADAPTER/CONTINUE: branch on 14B-Core or 14B-Coder (~150 MB)",
        "pdf_time": "Cluster: ~days on 8-64x H100 after Symon-14B scratch trunk",
        "new_time": "~2-6 hrs distilled <think> SFT; ~1-3 days if online GRPO",
        "verdict": ("SLOWER GRPO", "warn"),
        "disk": "~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M (shared if 14B unified)",
        "col_cls": "",
    },
    {
        "num": "5",
        "name": "Symon-14B-Coder",
        "sub": "(Code & FIM)",
        "ref": "Symon-14B Code FIM + RL",
        "href": "",
        "state": "Rung A+B (322M) DONE · Rung C (560M) DONE · Rung E (2.96B Scratch) LIVE NOW",
        "type": "Code completion (FIM) & unit-test RL (progressive scaling ladder)",
        "sources": "OpenCodeInstruct (CC-BY-4.0) + FIM spans + Python unit-test suites",
        "corpus": "A/B (322M) -> C (560M) DONE · E (2.96B) LIVE on RTX 5070 Ti + 94G RAM",
        "twist": "Fill-in-Middle (<|fim_*|>) + sandbox unit-test pass/fail GRPO RL across rungs",
        "ctx": "4K (A–C) -> 8K (D) -> 16K–32K (E–14B)",
        "sft": "Cached 4K code dialogues + deterministic FIM spans",
        "rl": "Subprocess Python unit-test pass/fail RL + DPO",
        "serve": "~7.2-9.0 GB Q4_K_M on 5070 Ti (A–C fit <=1.1 GiB); Commercial CPU :9200 serves Apache-2.0 gpt-oss-20b",
        "train_fit": "E (2.96B) running cleanly at ~2.4k tok/s (12.65/13.62 GB VRAM) on 5070 Ti",
        "reuse": "Two-Track IP: 100% First-Party Scratch (A–E) + Commercial CPU Open-Weight (:9200)",
        "pdf_time": "A/B/C DONE · E (2.96B) active LIVE · F/14B cluster phase",
        "new_time": "Coder-C (560M) DONE (step 2,772) -> Coder-E (2.96B) LIVE NOW -> Commercial Revenue Funded Hardware",
        "verdict": ("LATER SCALE", "focus"),
        "disk": "~28-30 GB BF16 / ~8.5-9.0 GB Q4_K_M (~150 MB LoRA)",
        "col_cls": "col-focus",
    },
    {
        "num": "6",
        "name": "Symon-21B-A3.6B-Pro",
        "sub": "(MoE + RLVR)",
        "ref": "Symon-21B Sparse MoE",
        "href": "",
        "state": "engine_ready (cluster 21B MoE slot; local Top-2 MoE tested at <=1B)",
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
        "pdf_time": "Cluster scratch: wks (512-2048x H100, zero external weights)",
        "new_time": "Cluster target (~3-7 days only for post-trunk adapter)",
        "verdict": ("SLOWER / TIGHT", "risk"),
        "disk": "~42 GB BF16 / ~11.3-13.8 GB MXFP4/Q4 (34% of free NVMe)",
        "col_cls": "",
    },
    {
        "num": "7",
        "name": "Symon-8B-Flow",
        "sub": "(Mamba-2 Hybrid)",
        "ref": "Symon-8B Mamba-2 Hybrid",
        "href": "",
        "state": "engine_ready (needs mamba_ssm + causal_conv1d on sm_120)",
        "type": "Mamba-2 SSM + selective attention layers",
        "sources": "Long-document web/book/code streams (128k+) + tool sets",
        "corpus": "Trillions tok cluster scratch; Local: <=1B Mamba-2 SSM prototypes",
        "twist": "Near-flat KV memory at ultra-long context",
        "ctx": "128k+ constant-state SSM",
        "sft": "Long-doc synthesis + tool SFT",
        "rl": "ProRL / preference tuning",
        "serve": "~5-8 GB (Q4/FP8)",
        "train_fit": "8B scratch requires cluster; small SSM prototypes fit on 5070 Ti",
        "reuse": "SSM blocks incompatible w/ Transformer weights; prompt/eval shared",
        "pdf_time": "Scratch: 1-3 wks (256-512x H100, zero external weights)",
        "new_time": "Cluster trunk required first (~3-10 hrs local adapt AFTER build)",
        "verdict": ("BUILD BOTTLENECK", "warn"),
        "disk": "~16 GB BF16 / ~4.8-5.5 GB Q4_K_M",
        "col_cls": "",
    },
    {
        "num": "8",
        "name": "Symon-12B-Vision",
        "sub": "(Vision-Lang)",
        "ref": "Symon-12B Vision-Lang",
        "href": "",
        "state": "engine_ready (cluster VLM trunk + local compact multimodal_omni)",
        "type": "Text + Image multimodal (dense + vision tower)",
        "sources": "Web text + alt-text image pairs, OCR docs, charts, UI screenshots",
        "corpus": "Text + image-text pairs; pre-extract vision features into 94 GB RAM",
        "twist": "SigLIP vision encoder + interleaved sliding attention",
        "ctx": "128k interleaved attn",
        "sft": "VQA / OCR / UI grounding SFT",
        "rl": "Multimodal RLHF",
        "serve": "~8-10 GB (Q4_K_M + mmproj)",
        "train_fit": "~13-15.5 GB VRAM freezing vision tower; AMD compute required",
        "reuse": "Vision projector stays paired w/ Symon 12B trunk",
        "pdf_time": "Scratch: 2-4 wks (512-1024x H100, zero external weights)",
        "new_time": "~8-24 hrs frozen-tower Vision-LoRA (image res capped)",
        "verdict": ("MATCHES / TIGHT", "warn"),
        "disk": "~24.4 GB BF16 / ~6.8-7.5 GB Q4_K_M + mmproj",
        "col_cls": "",
    },
    {
        "num": "9",
        "name": "Symon-7B-Omni",
        "sub": "(Voice + Vision)",
        "ref": "Symon-7B Omni Thinker-Talker",
        "href": "",
        "state": "engine_ready (audio/vision scaffold; needs multimodal adapters)",
        "type": "Dual Thinker-Talker (Text + Image + Audio-in/out)",
        "sources": "Text + ASR/speech audio + video/image pairs + speech transcripts",
        "corpus": "Multimodal pairs; pre-cache mel/vision features in 94 GB RAM",
        "twist": "Dual Thinker-Talker + TMRoPE temporal alignment",
        "ctx": "Multimodal temporal sync",
        "sft": "Multi-turn speech + vision SFT",
        "rl": "Audio prosody + helpfulness RL",
        "serve": "~7-10 GB (Q4/AWQ + audio)",
        "train_fit": "~9-12 GB Symon-trunk adapter SFT; cluster needed for 7B scratch",
        "reuse": "Audio/vision adapters tied to Omni-7B Thinker-Talker",
        "pdf_time": "Scratch: 2-4 wks (256+xH100) | 5070 Ti adapter: ~1-3 days",
        "new_time": "~6-16 hrs adapter SFT w/ RAM feature pre-caching",
        "verdict": ("FASTER W/ CACHE", "ok"),
        "disk": "~15-22 GB BF16 / ~5.5-7.5 GB Q4/AWQ",
        "col_cls": "",
    },
    {
        "num": "10",
        "name": "Symon-322M-* (4K Path A)",
        "sub": "(LIVE · OVERNIGHT)",
        "ref": "First-party 322M (local)",
        "href": "",
        "state": "LIVE NOW: Coder-A/B/C & ASAP-4 DONE (106 obj / 95 GiB MinIO) · Symon-Coder-E (2.96B) LIVE",
        "type": "Two-Track Commercial + Sovereign R&D (0 MiB VRAM CPU Serving + GPU Training)",
        "sources": "Track 1 Scratch: FineWeb-Edu + OpenCodeInstruct + SmolTalk/oasst2/Aya + HelpSteer2 · Track 2 Commercial: Apache-2.0 gpt-oss-20b CPU",
        "corpus": "Pre-cached NVMe: 81.3k Coder SFT + 68.7k Instruct SFT + 11.7k DPO + 2.96B Coder-E active",
        "twist": "0 MiB GPU stolen: gpt-oss-20b MXFP4 runs 8.28 tok/s on CPU/DDR4 + Symon Dot + SymonControl iOS",
        "ctx": "4K First-Party · 8K Commercial CPU · API Keys + Stripe Wallet",
        "sft": "Coder-6500 & Instruct-4K DONE · Symon-Coder-C (560M) DONE · Symon-Coder-E (2.96B) LIVE",
        "rl": "Coder-B (FIM+RL) DONE; 6500-DPO (62.5%); 4K-DPO (79.2%); Symon-Coder-E active",
        "serve": "CPU :9200 gpt-oss-20b MXFP4 (Apache-2.0) · NVMe /MinIO 670G · First-Party 27 GGUFs archived",
        "train_fit": "2.96B Coder-E running 2.4k tok/s (12.65/13.62 GB VRAM) while CPU serves :9200 cleanly",
        "reuse": "TWO-TRACK LAUNCH: Commercial API + Symon Dot + SymonControl iOS fund next AI node",
        "pdf_time": "~2 days 322M scratch · Two-Track Commercial LIVE",
        "new_time": "Coder-C DONE -> Coder-E (2.96B) LIVE · Commercial Pro 20B CPU + Dot + iOS App LIVE",
        "verdict": ("COMMERCIAL + R&D LIVE", "live"),
        "disk": "670G /MinIO (568G free) · 246G /SymonCloud (141G free) · 768G /home (199G free)",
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
            row("Architecture Class", ref_cell, cls="mono-sm"),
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
            row("Est. Disk &amp; NVMe Note<br>(349G /home + 103G /MinIO)", lambda m: m["disk"]),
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
      <div class="kicker">SyMoNeuRaL Commercial &amp; First-Party Engineering Blueprint · Updated Dec 11, 2026</div>
      <h1>Symon model roadmap, commercial revenue &amp; repo plan</h1>
      <div class="subtitle">SYMON (i9-10900KF · 94 GiB RAM · 768G /home + 670G /MinIO + 246G /SymonCloud · RTX 5070 Ti 16,303 MiB sm_120) · Two-Track Commercial + First-Party IP · Mirrored to iCloud.</div>
    </div>
    <div class="pill-top">Track 1 Scratch: Coder-C (560M) DONE · Coder-E (2.96B) LIVE | Track 2 Commercial: Pro 20B CPU + Dot + SymonControl iOS</div>
  </div>

  <div class="top-cards">
    <div class="card3">
      <h2>01 Commercial Launch (0 MiB VRAM CPU Serving)</h2>
      <p><strong>CPU Shootout Winner (`:9200`):</strong> Benchmarked Apache-2.0 candidates; <strong><code>gpt-oss-20b MXFP4</code></strong> (3.6B active MoE) ran <code>8.28 tok/s</code> with clean HMAC webhook &amp; JSON tool output (beating Qwen2.5-Coder-7B &amp; Qwen3-4B).</p>
      <p><strong>Revenue Surfaces:</strong> OpenAI Customer API keys (<code>symon_live_*</code>), <strong>Symon Dot</strong> (<code>Meet Your Dot</code>), Stripe token wallet, B2B appliances (<code>$500–$2,500</code>), &amp; native iOS app <strong><code>SymonControl</code></strong>.</p>
    </div>
    <div class="card3">
      <h2>02 First-Party R&amp;D: Coder-C DONE &rarr; Coder-E (2.96B) LIVE</h2>
      <p><strong>Verified S3 Vault (<code>106</code> objs / <code>95 GiB</code>):</strong> <code>/MinIO</code> expanded to <code>670G</code> (<code>568G</code> free), <code>/SymonCloud</code> trimmed to <code>246G</code> (<code>141G</code> free) with <code>symon-rclone-move</code> draining <code>gdrive</code>. <code>Symon-Coder-C</code> (<code>560M</code>) completed step <code>2,772</code>.</p>
      <p><strong><code>Symon-Coder-E</code> (<code>2.96B</code> Scratch) ACTIVE:</strong> Running live on RTX 5070 Ti (<code>12.65/13.62 GB VRAM</code>, ~<code>2.4k tok/s</code>) strictly isolated from Apache-2.0 commercial serving.</p>
    </div>
    <div class="card3">
      <h2>03 Packages audit: clean `.venv` &amp; `107/107` tests</h2>
      <p><strong>Verified Stack (`make test` GREEN):</strong> <code>training/test_all.py</code> (<code>12/12</code>), stack (<code>7/7</code>), unit (<code>107/107</code>), preflight (<code>23/23</code>). First-party engine apps (`ravencalc`, `sigils`, `streamer`, `voice`, `live`) &amp; Apple <code>SymonKit</code> wired cleanly.</p>
      <p><strong>100% Own-Weights Discipline:</strong> Zero third-party base checkpoints or external adapter shortcuts touch this workspace. Every 2B–21B track is reserved strictly for future multi-GPU first-party cluster scratch training.</p>
    </div>
  </div>

  <div class="sec-bar">
    <h2>Model Comparison — Updated SYMON Assessment (RTX 5070 Ti 16.3 GiB)</h2>
    <span class="sec-note">Direct 100% first-party path is LIVE (Col 10 &rarr; ASAP-4 Imager &rarr; Col 1 0.5B scratch on 5070 Ti); Cols 2–9 are strictly future multi-GPU cluster scratch tracks (zero external base weights).</span>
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

  <div class="bot-title">Active Overnight Pipeline, Reliability Watchdog &amp; Package Separation</div>
  <div class="bot-cards">
    <div class="box">
      <h3>Active 100% first-party continuous queue</h3>
      <p><strong>Rung A/B + ASAP 4/4 DONE:</strong> <code>Coder-6500</code> SFT+DPO, <strong>Coder-B (FIM+RL)</strong> (9 HF / 27 GGUFs) and <code>Sticker</code>/<code>Upscale</code>/<code>Generate</code>/<code>Restyle</code> all finished cleanly (<code>101/101</code> completed on <code>/MinIO</code> = <code>88.55 GiB</code>).</p>
      <p><strong>Coder Ladder Live (<code>coder_ladder_local_v1</code>):</strong> <strong>Symon-Coder-C (<code>560M</code> Scratch)</strong> training live on 5070 Ti &rarr; <strong>Symon-Coder-D (<code>1.16B</code> Scratch)</strong> next.</p>
    </div>
    <div class="box">
      <h3>Persistence, External /MinIO &amp; Satechi BiSync</h3>
      <p><strong>Dynamic Satechi NVMe Layout:</strong> <code>minio.service</code> runs on <code>/MinIO</code> (<code>/dev/sda1</code>, <code>103G</code>, <code>101</code> objects) beside <code>/SymonCloud</code> (<code>/dev/sda2</code>, <code>813G</code>, live <code>rclone bisync</code> for <code>~/gdrive</code>) &amp; <code>/home</code> (<code>768G</code>).</p>
      <p><strong>iCloud &amp; Cloud Mirror:</strong> Every regeneration via <code>build_brief_pdf.py</code> auto-mirrors to <code>/home/google/icloud/Symon_Model_Roadmap_and_Repo_Plan.pdf</code> alongside <code>SYMONFLEX</code>.</p>
    </div>
    <div class="box">
      <h3>Direct Next Scale-Up (100% First-Party Scratch)</h3>
      <p><strong>Unified Clean <code>.venv</code> Only:</strong> Zero external base downloads or third-party wrapper dependencies across any run or export (<code>SymonForCausalLM</code> / <code>symon</code> native arch).</p>
      <p><strong>Next On-Box Compute Allocation:</strong> Right now training <strong>Symon-Coder-C</strong> (<code>560M</code> scratch) &rarr; <strong>Symon-Coder-D</strong> (<code>1.16B</code> scratch), reserving 2B–21B purely for multi-GPU cluster runs.</p>
    </div>
  </div>

  <div class="ftr">
    <span><strong>SYMONSTACK / DIRECT FIRST-PARTY ROADMAP</strong> · 100% scratch-owned weights (SymonSaysLLC); zero external base models or external adapters; 2B–21B reserved for multi-GPU cluster scratch.</span>
    <span><strong>A2 LANDSCAPE | CODER-A/B + ASAP-4 DONE · CODER-C (560M) LIVE | DEC 11, 2026</strong></span>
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
    if ICLOUD_PDF.parent.is_dir():
        shutil.copyfile(OUT_PDF, ICLOUD_PDF)
        print(f"Mirrored to iCloud rclone mount -> {ICLOUD_PDF} ({ICLOUD_PDF.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
