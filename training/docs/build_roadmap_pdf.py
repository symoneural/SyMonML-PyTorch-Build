#!/usr/bin/env python3
"""
Generate the illustrated 5-page 10-Track LLM Engineering Roadmap & Checklist PDF:
  docs/common/LLM_10_Track_Roadmap_Guide.pdf

Draws crisp vector dependency diagrams, visual method schematics (YaRN, SFT, LoRA,
DPO, GRPO, MoE, GGUF Serving), an RTX 5070 Ti 16 GB VRAM budget chart across all
10 tracks, and printable step-by-step checklists to each recommended final checkpoint.

Usage:
  .venv/bin/python scripts/common/build_roadmap_pdf.py
"""

from __future__ import annotations

import math
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_PDF = ROOT_DIR / "docs" / "LLM_Roadmap_Guide.pdf"

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Sans", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("Sans-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("Sans-Oblique", str(FONT_DIR / "DejaVuSans-Oblique.ttf")))
pdfmetrics.registerFont(TTFont("Mono", str(FONT_DIR / "DejaVuSansMono.ttf")))
pdfmetrics.registerFont(TTFont("Mono-Bold", str(FONT_DIR / "DejaVuSansMono-Bold.ttf")))
pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans-Oblique", boldItalic="Sans-Bold")
pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="Mono-Bold")

NAVY = colors.HexColor("#0F172A")
SLATE = colors.HexColor("#334155")
MUTED = colors.HexColor("#64748B")
BORDER = colors.HexColor("#CBD5E1")
LIGHT_LINE = colors.HexColor("#E2E8F0")
WHITE = colors.white

INDIGO = colors.HexColor("#3B5BDB")
TEAL = colors.HexColor("#0D9488")
AMBER = colors.HexColor("#D97706")
CORAL = colors.HexColor("#DC2626")
PURPLE = colors.HexColor("#7C3AED")
EMERALD = colors.HexColor("#059669")
SKY = colors.HexColor("#0284C7")

TINT_INDIGO = colors.HexColor("#EEF2FF")
TINT_TEAL = colors.HexColor("#F0FDFA")
TINT_AMBER = colors.HexColor("#FFFBEB")
TINT_CORAL = colors.HexColor("#FEF2F2")
TINT_PURPLE = colors.HexColor("#F5F3FF")
TINT_SLATE = colors.HexColor("#F8FAFC")
TINT_GREEN = colors.HexColor("#ECFDF5")

PAGE_W, PAGE_H = letter
MARGIN_X = 36
MARGIN_TOP = 48
MARGIN_BOT = 38
CONTENT_W = PAGE_W - 2 * MARGIN_X

ST = {
    "h2": ParagraphStyle("h2", fontName="Sans-Bold", fontSize=10.2, leading=13.5, textColor=NAVY, spaceBefore=6, spaceAfter=3),
    "body": ParagraphStyle("body", fontName="Sans", fontSize=8.0, leading=11.4, textColor=SLATE, spaceAfter=3),
    "caption": ParagraphStyle("caption", fontName="Sans-Oblique", fontSize=7.1, leading=9.5, textColor=MUTED, spaceBefore=2, spaceAfter=5),
    "th": ParagraphStyle("th", fontName="Sans-Bold", fontSize=7.2, leading=9.2, textColor=WHITE),
    "td": ParagraphStyle("td", fontName="Sans", fontSize=7.0, leading=9.2, textColor=SLATE),
    "td_bold": ParagraphStyle("td_bold", fontName="Sans-Bold", fontSize=7.0, leading=9.2, textColor=NAVY),
    "td_code": ParagraphStyle("td_code", fontName="Mono", fontSize=6.4, leading=8.8, textColor=colors.HexColor("#1E3A8A")),
    "card_head": ParagraphStyle("card_head", fontName="Sans-Bold", fontSize=7.6, leading=9.8, textColor=WHITE),
    "card_body": ParagraphStyle("card_body", fontName="Sans", fontSize=6.9, leading=9.8, textColor=SLATE),
}


def add_arrow(d: Drawing, x1: float, y1: float, x2: float, y2: float, color=SLATE, sw=1.2, head=4.5):
    d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=sw))
    ang = math.atan2(y2 - y1, x2 - x1)
    p2 = (x2 - head * math.cos(ang - 0.42), y2 - head * math.sin(ang - 0.42))
    p3 = (x2 - head * math.cos(ang + 0.42), y2 - head * math.sin(ang + 0.42))
    d.add(Polygon([x2, y2, p2[0], p2[1], p3[0], p3[1]], fillColor=color, strokeColor=color, strokeWidth=0.4))


def node_box(d: Drawing, x: float, y: float, w: float, h: float, title: str, sub: str, col, bg):
    d.add(Rect(x, y, w, h, rx=4, ry=4, fillColor=bg, strokeColor=col, strokeWidth=1.0))
    d.add(Rect(x, y + h - 13, w, 13, rx=3, ry=3, fillColor=col, strokeWidth=0))
    d.add(Rect(x, y + h - 13, w, 4, fillColor=col, strokeWidth=0))
    d.add(String(x + w / 2, y + h - 9.5, title, fontName="Sans-Bold", fontSize=6.6, fillColor=WHITE, textAnchor="middle"))
    lines = sub.split("\n")
    yy = y + h - 22
    for ln in lines:
        d.add(String(x + w / 2, yy, ln, fontName="Sans", fontSize=6.0, fillColor=SLATE, textAnchor="middle"))
        yy -= 8.0


def section_banner(num: str, title: str, subtitle: str, accent):
    t = Table(
        [[
            Paragraph(f"<font name='Mono-Bold' color='white' size='10'>{num}</font>", ST["th"]),
            Paragraph(
                f"<font name='Sans-Bold' color='#0F172A' size='12'>{title}</font><br/>"
                f"<font name='Sans' color='#475569' size='7.6'>{subtitle}</font>",
                ST["body"],
            ),
        ]],
        colWidths=[28, CONTENT_W - 28],
    )
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), accent),
        ("BACKGROUND", (1, 0), (1, 0), TINT_SLATE),
        ("LINEBELOW", (0, 0), (-1, 0), 1.4, accent),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (1, 0), (1, 0), 8),
    ]))
    return t


def draw_dependency_map() -> Drawing:
    d = Drawing(CONTENT_W, 188)
    d.add(Rect(0, 0, CONTENT_W, 188, rx=6, ry=6, fillColor=TINT_SLATE, strokeColor=BORDER, strokeWidth=0.7))
    d.add(String(12, 174, "END-TO-END 10-TRACK LLM ENGINEERING ROADMAP (SINGLE 16 GB RTX 5070 Ti)", fontName="Sans-Bold", fontSize=7.8, fillColor=NAVY))

    # Row 1: Pretraining Foundation (Tracks 1 -> 2 -> 3)
    node_box(d, 14, 126, 146, 38, "1. tiny_transformer [DONE]", "10.75M Char · Shakespeare\nbest.pt val_loss 1.493", EMERALD, TINT_GREEN)
    node_box(d, 196, 126, 148, 38, "2. tinystories_322m [ACTIVE]", "322.1M BPE · 474M Story Tok\nCircuit emergence (step 55)", TEAL, TINT_TEAL)
    node_box(d, 380, 126, 146, 38, "3. fineweb_322m [97% DONE]", "322.1M BPE · 2.50B Web Tok\nbest.pt 3.0979 @ 17k -> 18k", INDIGO, TINT_INDIGO)
    add_arrow(d, 160, 145, 196, 145, color=EMERALD)
    add_arrow(d, 344, 145, 380, 145, color=TEAL)

    # Row 2: Mid-training, SFT, LoRA, MoE branching from Track 3
    node_box(d, 14, 68, 120, 38, "4. long_context_322m", "1k -> 4k RoPE (theta 100k)\n--grad-ckpt mid-training", SKY, colors.HexColor("#F0F9FF"))
    node_box(d, 146, 68, 120, 38, "5. sft_chat_322m", "ChatML Instruction SFT\nAssistant-only loss (-100)", PURPLE, TINT_PURPLE)
    node_box(d, 278, 68, 120, 38, "6. lora_domain_322m", "LoRA Adapters (r=16)\n<15 MB adapter · ~5 GB VRAM", AMBER, TINT_AMBER)
    node_box(d, 410, 68, 116, 38, "9. moe_sparse_600m", "8 Experts · Top-2 Router\n~600M total / ~220M active", CORAL, TINT_CORAL)

    # Arrows from Track 3 down to Row 2
    d.add(Line(453, 126, 453, 115, strokeColor=INDIGO, strokeWidth=1.1))
    d.add(Line(74, 115, 468, 115, strokeColor=INDIGO, strokeWidth=1.1))
    for cx in (74, 206, 338, 468):
        add_arrow(d, cx, 115, cx, 106, color=INDIGO, sw=1.1, head=4.0)

    # Row 3: Alignment, Reasoning RL, Quantize & Serve
    node_box(d, 56, 12, 136, 38, "7. dpo_align_322m", "Direct Preference Optim.\nPolicy + frozen ref (beta=0.1)", PURPLE, TINT_PURPLE)
    node_box(d, 210, 12, 146, 38, "8. reasoning_grpo_322m", "Verifiable-Reward RL (GRPO)\n<think> + Python math verifier", CORAL, TINT_CORAL)
    node_box(d, 374, 12, 152, 38, "10. quant_serve_322m", "Eval + GGUF Q4_K_M (~200 MB)\nOpenAI HTTP API (>120 tok/s)", EMERALD, TINT_GREEN)

    add_arrow(d, 175, 68, 124, 50, color=PURPLE)
    add_arrow(d, 192, 31, 210, 31, color=CORAL)
    add_arrow(d, 240, 68, 410, 50, color=EMERALD)
    add_arrow(d, 356, 31, 374, 31, color=EMERALD)
    return d


def draw_method_diagrams() -> Drawing:
    d = Drawing(CONTENT_W, 330)
    w_half = 264
    h_card = 156

    # Card 1 (Top-Left): ChatML SFT Masking + LoRA Low-Rank
    d.add(Rect(0, 172, w_half, h_card, rx=6, ry=6, fillColor=WHITE, strokeColor=PURPLE, strokeWidth=0.9))
    d.add(Rect(0, 310, w_half, 18, rx=5, ry=5, fillColor=PURPLE, strokeWidth=0))
    d.add(String(10, 316, "TRACKS 5 & 6: CHATML SFT MASKING & LoRA ADAPTERS", fontName="Sans-Bold", fontSize=7.0, fillColor=WHITE))

    d.add(String(10, 297, "A. SFT Assistant-Only Loss Mask (ignore_index = -100):", fontName="Sans-Bold", fontSize=6.6, fillColor=NAVY))
    toks = [("<|im_start|>user", MUTED, TINT_SLATE, "mask"), ("Why is sky blue?", MUTED, TINT_SLATE, "mask"),
            ("<|im_start|>asst", PURPLE, TINT_PURPLE, "TRAIN"), ("Rayleigh scatter", EMERALD, TINT_GREEN, "TRAIN")]
    tx = 10
    for txt, col, bg, tag in toks:
        bw = 60
        d.add(Rect(tx, 267, bw, 22, rx=3, ry=3, fillColor=bg, strokeColor=col, strokeWidth=0.7))
        d.add(String(tx + bw / 2, 280, txt, fontName="Mono", fontSize=5.2, fillColor=NAVY, textAnchor="middle"))
        d.add(String(tx + bw / 2, 270.5, tag, fontName="Sans-Bold", fontSize=5.4, fillColor=col, textAnchor="middle"))
        tx += bw + 3

    d.add(Line(10, 256, w_half - 10, 256, strokeColor=LIGHT_LINE, strokeWidth=0.8))
    d.add(String(10, 243, "B. LoRA Low-Rank Adapter (Train <2% Params, ~5 GB VRAM):", fontName="Sans-Bold", fontSize=6.6, fillColor=NAVY))
    node_box(d, 10, 198, 42, 34, "Input x", "(B,T,1024)", SLATE, TINT_SLATE)
    node_box(d, 72, 214, 96, 24, "Frozen W0 (BF16)", "1024x1024 (no grad)", SKY, colors.HexColor("#F0F9FF"))
    node_box(d, 72, 180, 44, 28, "A (r=16)", "1024->16", AMBER, TINT_AMBER)
    node_box(d, 124, 180, 44, 28, "B (init 0)", "16->1024", AMBER, TINT_AMBER)
    node_box(d, 188, 198, 66, 34, "Sum + Merge", "W0x + (a/r)BAx\n<15 MB file!", EMERALD, TINT_GREEN)
    add_arrow(d, 52, 222, 72, 226, color=SKY, head=3.5)
    add_arrow(d, 52, 206, 72, 194, color=AMBER, head=3.5)
    add_arrow(d, 116, 194, 124, 194, color=AMBER, head=3.5)
    add_arrow(d, 168, 226, 188, 220, color=SKY, head=3.5)
    add_arrow(d, 168, 194, 188, 208, color=AMBER, head=3.5)

    # Card 2 (Top-Right): DPO + GRPO Verifiable RL
    rx = 276
    d.add(Rect(rx, 172, w_half, h_card, rx=6, ry=6, fillColor=WHITE, strokeColor=CORAL, strokeWidth=0.9))
    d.add(Rect(rx, 310, w_half, 18, rx=5, ry=5, fillColor=CORAL, strokeWidth=0))
    d.add(String(rx + 10, 316, "TRACKS 7 & 8: DPO ALIGNMENT & GRPO REASONING RL", fontName="Sans-Bold", fontSize=7.0, fillColor=WHITE))

    d.add(String(rx + 10, 297, "A. DPO Preference Margin (Policy vs. Frozen 615 MB Ref):", fontName="Sans-Bold", fontSize=6.6, fillColor=NAVY))
    node_box(d, rx + 10, 258, 64, 32, "Pair (x, yw, yl)", "Chosen vs\nRejected", SLATE, TINT_SLATE)
    node_box(d, rx + 88, 274, 76, 20, "Policy (Train)", "grad_ckpt ON", PURPLE, TINT_PURPLE)
    node_box(d, rx + 88, 251, 76, 20, "Ref (Frozen)", "BF16 no_grad", SKY, colors.HexColor("#F0F9FF"))
    node_box(d, rx + 180, 258, 74, 32, "DPO Loss", "Push chosen UP\nrejected DOWN", EMERALD, TINT_GREEN)
    add_arrow(d, rx + 74, 280, rx + 88, 284, color=PURPLE, head=3.5)
    add_arrow(d, rx + 74, 266, rx + 88, 261, color=SKY, head=3.5)
    add_arrow(d, rx + 164, 284, rx + 180, 278, color=PURPLE, head=3.5)
    add_arrow(d, rx + 164, 261, rx + 180, 268, color=SKY, head=3.5)

    d.add(Line(rx + 10, 245, rx + w_half - 10, 245, strokeColor=LIGHT_LINE, strokeWidth=0.8))
    d.add(String(rx + 10, 232, "B. GRPO Verifiable-Reward Loop (Zero Critic Network!):", fontName="Sans-Bold", fontSize=6.6, fillColor=NAVY))
    node_box(d, rx + 10, 184, 54, 40, "Math Prompt", "Sample G=4\n<think> runs", INDIGO, TINT_INDIGO)
    node_box(d, rx + 76, 184, 58, 40, "Py Verifier", "Exact answer?\nR in {0, 1}", AMBER, TINT_AMBER)
    node_box(d, rx + 146, 184, 52, 40, "Group Adv.", "(r - mean)\n/ std", CORAL, TINT_CORAL)
    node_box(d, rx + 208, 184, 48, 40, "Policy Step", "Clip + KL\nupdate", EMERALD, TINT_GREEN)
    add_arrow(d, rx + 64, 204, rx + 76, 204, color=INDIGO, head=3.5)
    add_arrow(d, rx + 134, 204, rx + 146, 204, color=AMBER, head=3.5)
    add_arrow(d, rx + 198, 204, rx + 208, 204, color=CORAL, head=3.5)

    # Card 3 (Bottom-Left): Track 9 Sparse MoE
    d.add(Rect(0, 4, w_half, h_card, rx=6, ry=6, fillColor=WHITE, strokeColor=AMBER, strokeWidth=0.9))
    d.add(Rect(0, 142, w_half, 18, rx=5, ry=5, fillColor=AMBER, strokeWidth=0))
    d.add(String(10, 148, "TRACK 9: SPARSE MoE (8 EXPERTS · TOP-2 ROUTING)", fontName="Sans-Bold", fontSize=7.0, fillColor=WHITE))

    node_box(d, 10, 56, 48, 44, "Token x", "(1024-d)\nfrom Attn", INDIGO, TINT_INDIGO)
    node_box(d, 72, 62, 52, 34, "Router", "Linear->8\nTop-2 probs", AMBER, TINT_AMBER)
    add_arrow(d, 58, 78, 72, 78, color=INDIGO, head=3.5)

    for idx in range(4):
        ey = 112 - idx * 27
        active = idx in (0, 2)
        lbl = f"Expert {idx*2+1}/{idx*2+2}"
        col = EMERALD if active else MUTED
        bg = TINT_GREEN if active else TINT_SLATE
        d.add(Rect(140, ey, 60, 20, rx=3, ry=3, fillColor=bg, strokeColor=col, strokeWidth=0.9 if active else 0.5))
        d.add(String(170, ey + 7, f"{lbl} {'(ON)' if active else '(skip)'}", fontName="Sans-Bold" if active else "Sans", fontSize=5.6, fillColor=NAVY if active else MUTED, textAnchor="middle"))
        if active:
            add_arrow(d, 124, 79, 140, ey + 10, color=EMERALD, sw=1.0, head=3.5)
            add_arrow(d, 200, ey + 10, 214, 79, color=EMERALD, sw=1.0, head=3.5)

    node_box(d, 214, 58, 42, 42, "Weighted", "p1*E1 +\np2*E2", EMERALD, TINT_GREEN)
    d.add(String(10, 14, "600M total capacity, ~220M active FLOPs/token + aux load-balance loss!", fontName="Sans-Oblique", fontSize=6.1, fillColor=SLATE))

    # Card 4 (Bottom-Right): Track 4 Long-Context + Track 10 Quantize & Serve
    d.add(Rect(rx, 4, w_half, h_card, rx=6, ry=6, fillColor=WHITE, strokeColor=TEAL, strokeWidth=0.9))
    d.add(Rect(rx, 142, w_half, 18, rx=5, ry=5, fillColor=TEAL, strokeWidth=0))
    d.add(String(rx + 10, 148, "TRACKS 4 & 10: 4K CONTEXT & GGUF API SERVING", fontName="Sans-Bold", fontSize=7.0, fillColor=WHITE))

    d.add(String(rx + 10, 128, "A. Track 4 — RoPE Context Extension (1,024 -> 4,096 tokens):", fontName="Sans-Bold", fontSize=6.6, fillColor=NAVY))
    node_box(d, rx + 10, 92, 74, 28, "1k Base Weights", "theta = 10,000", INDIGO, TINT_INDIGO)
    node_box(d, rx + 98, 92, 76, 28, "ABF / YaRN Scale", "theta = 100,000", SKY, colors.HexColor("#F0F9FF"))
    node_box(d, rx + 188, 92, 66, 28, "4k Mid-Train", "2k steps · 96 MB KV", TEAL, TINT_TEAL)
    add_arrow(d, rx + 84, 106, rx + 98, 106, color=SKY, head=3.5)
    add_arrow(d, rx + 174, 106, rx + 188, 106, color=TEAL, head=3.5)

    d.add(Line(rx + 10, 81, rx + w_half - 10, 81, strokeColor=LIGHT_LINE, strokeWidth=0.8))
    d.add(String(rx + 10, 68, "B. Track 10 — Export, Quantize & Serve (Model <-> Server <-> UI):", fontName="Sans-Bold", fontSize=6.6, fillColor=NAVY))
    node_box(d, rx + 10, 22, 54, 38, "best.pt", "713 MB\nBF16", PURPLE, TINT_PURPLE)
    node_box(d, rx + 74, 22, 56, 38, "Q4_K_M", "~200 MB\nGGUF", AMBER, TINT_AMBER)
    node_box(d, rx + 140, 22, 54, 38, "HTTP API", "llama-server\n>120 tok/s", TEAL, TINT_TEAL)
    node_box(d, rx + 204, 22, 50, 38, "Your UI", "Browser /\nMCP Client", EMERALD, TINT_GREEN)
    add_arrow(d, rx + 64, 41, rx + 74, 41, color=AMBER, head=3.5)
    add_arrow(d, rx + 130, 41, rx + 140, 41, color=TEAL, head=3.5)
    add_arrow(d, rx + 194, 41, rx + 204, 41, color=EMERALD, head=3.5)
    return d


def draw_vram_budget_chart() -> Drawing:
    d = Drawing(CONTENT_W, 248)
    d.add(Rect(0, 0, CONTENT_W, 248, rx=6, ry=6, fillColor=WHITE, strokeColor=BORDER, strokeWidth=0.7))
    d.add(String(12, 232, "RTX 5070 Ti (16 GB) PYTORCH VRAM BUDGET ACROSS ALL 10 TRACKS", fontName="Sans-Bold", fontSize=8.0, fillColor=NAVY))

    rows = [
        ("1. tiny_transformer (10.75M · train)", 1.60, EMERALD, "1.60 GB train | 0.09 GB infer [VERIFIED]"),
        ("2. tinystories_322m (mb=8 × 16)", 13.66, TEAL, "13.66 GB PyTorch (14.4 GiB smi) [VERIFIED]"),
        ("3. fineweb_322m (mb=9 × 14 max)", 14.51, INDIGO, "14.51 GB PyTorch (15.3 GiB smi) [VERIFIED]"),
        ("4. long_context_322m (4k, ckpt)", 12.50, SKY, "~12.5 GB (--grad-ckpt, mb=2) [TARGET]"),
        ("5. sft_chat_322m (full ChatML SFT)", 12.20, PURPLE, "~11–13 GB (mb=4–8) [TARGET]"),
        ("6. lora_domain_322m (r=16 LoRA)", 5.50, AMBER, "~4.5–6.5 GB (dual-monitor safe!) [TARGET]"),
        ("7. dpo_align_322m (policy + ref)", 13.00, PURPLE, "~12–13.5 GB (--grad-ckpt + 0.6 GB ref) [TARGET]"),
        ("8. reasoning_grpo_322m (GRPO RL)", 12.80, CORAL, "~11–13.5 GB (KV rollouts + ckpt) [TARGET]"),
        ("9. moe_sparse_600m (8x Top-2 MoE)", 14.00, CORAL, "~13.5–14.5 GB (--grad-ckpt, mb=4) [TARGET]"),
        ("10. quant_serve_322m (Q4_K_M API)", 0.35, EMERALD, "~0.25–0.35 GB serving (>120 tok/s!) [TARGET]"),
    ]
    x0, bw = 174, 215
    cap_x = x0 + (14.8 / 16.0) * bw
    lim_x = x0 + (15.54 / 16.0) * bw
    d.add(Line(cap_x, 22, cap_x, 218, strokeColor=AMBER, strokeWidth=0.9, strokeDashArray=[3, 2]))
    d.add(Line(lim_x, 22, lim_x, 218, strokeColor=CORAL, strokeWidth=1.0, strokeDashArray=[2, 2]))
    d.add(String(cap_x - 2, 11, "14.8 GB guard", fontName="Mono-Bold", fontSize=5.8, fillColor=AMBER, textAnchor="end"))
    d.add(String(lim_x + 2, 11, "15.54 GB max", fontName="Mono-Bold", fontSize=5.8, fillColor=CORAL))

    for i, (lbl, gb, col, note) in enumerate(rows):
        y = 204 - i * 19.5
        d.add(String(x0 - 6, y + 3.5, lbl, fontName="Sans-Bold" if i < 3 else "Sans", fontSize=6.4, fillColor=NAVY, textAnchor="end"))
        w = max(4.0, (gb / 16.0) * bw)
        d.add(Rect(x0, y, w, 12.5, rx=2, ry=2, fillColor=col))
        d.add(String(x0 + bw + 8, y + 3.5, note, fontName="Mono" if i < 3 else "Sans", fontSize=5.9, fillColor=SLATE))
    return d


class RoadmapDoc(BaseDocTemplate):
    def __init__(self, filename, **kw):
        super().__init__(filename, **kw)
        fc = Frame(MARGIN_X, MARGIN_BOT, CONTENT_W, PAGE_H - MARGIN_BOT - 34, id="cover", topPadding=0, bottomPadding=0, leftPadding=0, rightPadding=0)
        fb = Frame(MARGIN_X, MARGIN_BOT, CONTENT_W, PAGE_H - MARGIN_BOT - MARGIN_TOP, id="body", topPadding=0, bottomPadding=0, leftPadding=0, rightPadding=0)
        self.addPageTemplates([
            PageTemplate(id="Cover", frames=[fc], onPage=self.on_cover),
            PageTemplate(id="Body", frames=[fb], onPage=self.on_body),
        ])

    def on_cover(self, canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, PAGE_H - 122, PAGE_W, 122, fill=1, stroke=0)
        canvas.setFillColor(INDIGO)
        canvas.rect(0, PAGE_H - 126, PAGE_W * 0.55, 4, fill=1, stroke=0)
        canvas.setFillColor(EMERALD)
        canvas.rect(PAGE_W * 0.55, PAGE_H - 126, PAGE_W * 0.45, 4, fill=1, stroke=0)
        canvas.setFillColor(colors.HexColor("#93C5FD"))
        canvas.setFont("Sans-Bold", 8.2)
        canvas.drawString(MARGIN_X, PAGE_H - 34, "SYMONMODELTRAINING  •  10-TRACK LLM ENGINEERING CURRICULUM  •  RTX 5070 Ti (16 GB)")
        canvas.setFillColor(WHITE)
        canvas.setFont("Sans-Bold", 20)
        canvas.drawString(MARGIN_X, PAGE_H - 62, "10-Track LLM Roadmap & Checklist Guide")
        canvas.setFillColor(colors.HexColor("#CBD5E1"))
        canvas.setFont("Sans", 9.6)
        canvas.drawString(MARGIN_X, PAGE_H - 82, "From 10.75M Scratch Pretraining to Long-Context, ChatML SFT, LoRA, DPO, GRPO, MoE & Local GGUF Serving")
        canvas.setFont("Sans-Oblique", 8.0)
        canvas.setFillColor(colors.HexColor("#94A3B8"))
        canvas.drawString(MARGIN_X, PAGE_H - 102, "Companion to Transformer_Visual_Reference_Guide.pdf, docs/common/theory.md & docs/common/evidence.md")
        canvas.setStrokeColor(LIGHT_LINE)
        canvas.line(MARGIN_X, 26, PAGE_W - MARGIN_X, 26)
        canvas.setFillColor(MUTED)
        canvas.setFont("Sans", 7.2)
        canvas.drawString(MARGIN_X, 14, "Generated by scripts/common/build_roadmap_pdf.py  •  Canonical Architecture + 10 Track Checklists")
        canvas.drawRightString(PAGE_W - MARGIN_X, 14, "Page 1")
        canvas.restoreState()

    def on_body(self, canvas, doc):
        canvas.saveState()
        canvas.setFillColor(MUTED)
        canvas.setFont("Sans-Bold", 7.2)
        canvas.drawString(MARGIN_X, PAGE_H - 28, "SYMONMODELTRAINING — 10-TRACK LLM ROADMAP & FINAL-CHECKPOINT CHECKLISTS")
        canvas.setFont("Sans", 7.2)
        canvas.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 28, "RTX 5070 Ti (16 GB)  •  PyTorch 2.15 + CUDA 13.4")
        canvas.setStrokeColor(LIGHT_LINE)
        canvas.line(MARGIN_X, PAGE_H - 34, PAGE_W - MARGIN_X, PAGE_H - 34)
        canvas.line(MARGIN_X, 26, PAGE_W - MARGIN_X, 26)
        canvas.setFont("Sans", 7.2)
        canvas.drawString(MARGIN_X, 14, "Track every checkpoint milestone in docs/common/ROADMAP_CHECKLIST.md")
        canvas.setFont("Sans-Bold", 7.4)
        canvas.setFillColor(NAVY)
        canvas.drawRightString(PAGE_W - MARGIN_X, 14, f"Page {doc.page}")
        canvas.restoreState()


def build_checklist_grid(cards):
    card_w = (CONTENT_W - 10) / 2.0
    flowables = []
    for i in range(0, len(cards), 2):
        row = []
        for title, col, bg, html in cards[i : i + 2]:
            box = Table(
                [[Paragraph(title, ST["card_head"])], [Paragraph(html, ST["card_body"])]],
                colWidths=[card_w],
            )
            box.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (0, 0), col),
                ("BACKGROUND", (0, 1), (0, 1), bg),
                ("BOX", (0, 0), (-1, -1), 0.7, col),
                ("TOPPADDING", (0, 0), (0, 0), 3.8),
                ("BOTTOMPADDING", (0, 0), (0, 0), 3.8),
                ("TOPPADDING", (0, 1), (0, 1), 5.0),
                ("BOTTOMPADDING", (0, 1), (0, 1), 5.0),
                ("LEFTPADDING", (0, 0), (-1, -1), 6.5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6.5),
            ]))
            row.append(box)
        grid = Table([row], colWidths=[card_w, card_w])
        grid.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (0, 0), 0),
            ("RIGHTPADDING", (0, 0), (0, 0), 5),
            ("LEFTPADDING", (1, 0), (1, 0), 5),
            ("RIGHTPADDING", (1, 0), (1, 0), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6.5),
        ]))
        flowables.append(grid)
    return flowables


def build_pdf():
    OUT_PDF.parent.mkdir(parents=True, exist_ok=True)
    doc = RoadmapDoc(str(OUT_PDF), pagesize=letter, title="SymonModelTraining 10-Track LLM Roadmap Guide", author="Antigravity")
    story = []

    # PAGE 1: Cover, Dependency Flowchart & 10-Track Scorecard
    story.append(Spacer(1, 96))
    story.append(draw_dependency_map())
    story.append(Paragraph("Figure 1: Dependency graph from Track 1 (10.75M baseline) through Track 3 (322M FineWeb-Edu base LLM) into all 7 modern post-training, MoE, and serving tracks.", ST["caption"]))
    story.append(Paragraph("<b>Master 10-Track Scorecard — Architectures, VRAM Budgets & Recommended Final Checkpoints</b>", ST["h2"]))

    headers = ["#", "Track Folder", "Architecture Package", "Target VRAM", "Status", "Recommended Final Artifact"]
    rows = [
        ["1", "tiny_transformer", "architectures/tiny_char (10.75M)", "1.60 GB", "Done", "checkpoints/tiny_transformer/best.pt (val <= 1.50)"],
        ["2", "tinystories_322m", "architectures/modern_dense (322M)", "13.66 GB", "In Prog.", "checkpoints/tinystories_322m/best.pt (val <= 2.10)"],
        ["3", "fineweb_322m", "architectures/modern_dense (322M)", "14.51 GB", "97% Done", "checkpoints/fineweb_322m/best.pt (18k, <= 3.05)"],
        ["4", "long_context_322m", "architectures/modern_dense (4k)", "~12.5 GB", "Planned", "checkpoints/long_context_322m/best.pt (4k ctx)"],
        ["5", "sft_chat_322m", "architectures/modern_dense (322M)", "~12.2 GB", "Planned", "checkpoints/sft_chat_322m/best.pt (ChatML Q&A)"],
        ["6", "lora_domain_322m", "architectures/adapters_lora (r=16)", "~5.5 GB", "Planned", "checkpoints/lora_domain_322m/adapter_best.pt (<15M)"],
        ["7", "dpo_align_322m", "architectures/modern_dense (+ref)", "~13.0 GB", "Planned", "checkpoints/dpo_align_322m/best.pt (margin > 0.5)"],
        ["8", "reasoning_grpo_322m", "architectures/modern_dense (RL)", "~12.8 GB", "Planned", "checkpoints/reasoning_grpo_322m/best.pt (+15% p@1)"],
        ["9", "moe_sparse_600m", "architectures/modern_moe (8x Top2)", "~14.0 GB", "Planned", "checkpoints/moe_sparse_600m/best.pt (val <= 2.95)"],
        ["10", "quant_serve_322m", "GGUF Q4_K_M / Q8_0 + HTTP API", "0.35 GB", "Planned", "checkpoints/quant_serve_322m/sft_322m_q4_k_m.gguf"],
    ]
    data = [[Paragraph(h, ST["th"]) for h in headers]]
    for r in rows:
        data.append([
            Paragraph(r[0], ST["td_bold"]),
            Paragraph(r[1], ST["td_code"]),
            Paragraph(r[2], ST["td"]),
            Paragraph(r[3], ST["td_code"]),
            Paragraph(r[4], ST["td_bold"]),
            Paragraph(r[5], ST["td_code"]),
        ])
    tbl = Table(data, colWidths=[18, 92, 134, 52, 46, 198], repeatRows=1)
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.0),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4.0),
    ]
    for ri in range(1, len(data)):
        if ri % 2 == 0:
            cmds.append(("BACKGROUND", (0, ri), (-1, ri), TINT_SLATE))
    tbl.setStyle(TableStyle(cmds))
    story.append(tbl)
    story.append(NextPageTemplate("Body"))
    story.append(PageBreak())

    # PAGE 2: Visual Architecture & Method Diagrams
    story.append(section_banner("01", "How Tracks 4–10 Work Under the Hood", "Visual schematics for Long-Context YaRN, ChatML SFT, LoRA, DPO, GRPO Reasoning RL, Sparse MoE, and GGUF Serving.", INDIGO))
    story.append(Spacer(1, 8))
    story.append(draw_method_diagrams())
    story.append(Paragraph("Figure 2: Core mechanics behind every advanced LLM method in your curriculum — all reusing your clean architectures/ package and RTX 5070 Ti tooling.", ST["caption"]))
    story.append(Spacer(1, 6))
    story.append(Paragraph("<b>Why Separating architectures/ from Training Tracks Is Canonical</b>", ST["h2"]))
    story.append(Paragraph(
        "Tracks 2, 3, 4, 5, 7, 8, and 10 all use the <b>exact same neural network</b> (<font name='Mono'>architectures/modern_dense/model_322m.py</font>) "
        "— what changes between tracks is the <b>dataset, loss function, optimizer schedule, or adapter wrapper</b>. "
        "Separating <font name='Mono'>architectures/</font> (pure PyTorch models) from <font name='Mono'>docs/</font>, <font name='Mono'>training_scripts/</font>, "
        "<font name='Mono'>checkpoints/</font>, <font name='Mono'>data/</font>, and <font name='Mono'>runs/</font> eliminates duplicate model files and keeps your repository aligned with Meta torchtitan, Karpathy nanochat, and HuggingFace nanotron.",
        ST["body"],
    ))
    story.append(PageBreak())

    # PAGE 3: RTX 5070 Ti VRAM Budget Chart & Checklists 1-4
    story.append(section_banner("02", "RTX 5070 Ti (16 GB) VRAM Budget & Checklists (Tracks 1–4)", "Every track stays safely under your 14.8 GB PyTorch guard (15.54 GB headless GPU limit).", TEAL))
    story.append(Spacer(1, 6))
    story.append(draw_vram_budget_chart())
    story.append(Paragraph("Figure 3: Verified PyTorch VRAM for Tracks 1–3 alongside engineered targets for Tracks 4–10 using --grad-ckpt, LoRA, and GGUF quantization.", ST["caption"]))
    story.append(Spacer(1, 4))

    cards_p3 = [
        ("Track 1 · tiny_transformer [DONE]", EMERALD, TINT_GREEN,
         "<b>Target:</b> <font name='Mono'>checkpoints/tiny_transformer/best.pt</font><br/>"
         "[x] 64 MB BF16 CUDA proof &amp; tiny_shakespeare.txt (1.1 MB)<br/>"
         "[x] 2,500 steps compiled (~846k char/s, 1.60 GB VRAM)<br/>"
         "[x] Caught overfit at 2,500; saved best val=1.493 @ 2,250<br/>"
         "[x] Verified 96 MB standalone inference (17× smaller)"),
        ("Track 2 · tinystories_322m [IN PROGRESS]", TEAL, TINT_TEAL,
         "<b>Target:</b> <font name='Mono'>checkpoints/tinystories_322m/best.pt</font> (val &lt;= 2.10)<br/>"
         "[x] Built 474M BPE uint16 shard (913 MB) &amp; passed preflight<br/>"
         "[x] 100-step smoke test (step-55 phase transition, val 4.18)<br/>"
         "[ ] Run <font name='Mono'>resume_2000.sh</font> (262M tokens, ~2.4 hrs)<br/>"
         "[ ] Verify coherent multi-paragraph stories &amp; 5/5 sanity"),
        ("Track 3 · fineweb_322m [97% DONE]", INDIGO, TINT_INDIGO,
         "<b>Target:</b> <font name='Mono'>checkpoints/fineweb_322m/best.pt</font> (18k, &lt;= 3.05)<br/>"
         "[x] Headless AMD mode (+1.36 GB) &amp; 2.50B BPE shard (4.78 GB)<br/>"
         "[x] Steps 1–8.5k (mb=8) &amp; 8.5k–17.46k (mb=9, 15.3 GiB, 30.7k/s)<br/>"
         "[x] Step 17,000 WSD cooldown: <b>val_loss 3.0979 (ppl 22.15)</b><br/>"
         "[ ] Resume final 1,000 steps (<font name='Mono'>train_mb9_15k.sh</font>) &amp; verify 5/5"),
        ("Track 4 · long_context_322m [PLANNED]", SKY, colors.HexColor("#F0F9FF"),
         "<b>Target:</b> <font name='Mono'>checkpoints/long_context_322m/best.pt</font> (4k ctx)<br/>"
         "[ ] Filter &gt;=4,096-tok FineWeb docs (~300M tok) in data/<br/>"
         "[ ] Set context_len=4096, rope_theta=100k, --grad-ckpt<br/>"
         "[ ] Pass 3-step VRAM preflight (&lt;14.5 GB) &amp; mid-train 2k steps<br/>"
         "[ ] Pass Needle-in-a-Haystack retrieval across 1k–4k positions"),
    ]
    story.extend(build_checklist_grid(cards_p3))
    story.append(PageBreak())

    # PAGE 4: Checklists 5-10
    story.append(section_banner("03", "Actionable Checklists — Tracks 5 through 10", "From Base LLM to Chat Assistant, LoRA Domain Specialist, DPO Alignment, GRPO Reasoning, Sparse MoE & GGUF API.", PURPLE))
    story.append(Spacer(1, 8))

    cards_p4 = [
        ("Track 5 · sft_chat_322m [PLANNED]", PURPLE, TINT_PURPLE,
         "<b>Target:</b> <font name='Mono'>checkpoints/sft_chat_322m/best.pt</font> (ChatML Q&amp;A)<br/>"
         "[ ] Format 50k–100k clean dialogues using spare IDs 50257/50258<br/>"
         "[ ] Implement &amp; test assistant-only loss mask (ignore_index=-100)<br/>"
         "[ ] Train 2–3 epochs (lr 2e-5-&gt;2e-6, dropout 0.05) from Track 3<br/>"
         "[ ] Verify clean &lt;|im_end|&gt; stopping &amp; 20-prompt chat rubric<br/>"
         "[ ] Save best held-out assistant val_loss checkpoint"),
        ("Track 6 · lora_domain_322m [PLANNED]", AMBER, TINT_AMBER,
         "<b>Target:</b> <font name='Mono'>adapter_best.pt</font> (&lt;15 MB) + merged <font name='Mono'>best.pt</font><br/>"
         "[ ] Build <font name='Mono'>LoRALinear</font> (r=16, alpha=32) in architectures/adapters_lora<br/>"
         "[ ] Pass init-identity (diff=0.0) &amp; merge-equivalence (&lt;1e-5) tests<br/>"
         "[ ] Prepare custom domain docs/code in data/lora_domain_322m/<br/>"
         "[ ] Train &lt;2% params (~5 GB VRAM!) tracking general forgetting<br/>"
         "[ ] Export tiny adapter + zero-overhead merged BF16 best.pt"),
        ("Track 7 · dpo_align_322m [PLANNED]", PURPLE, TINT_PURPLE,
         "<b>Target:</b> <font name='Mono'>checkpoints/dpo_align_322m/best.pt</font> (margin &gt; 0.5)<br/>"
         "[ ] Prepare 20k–50k (prompt, chosen, rejected) pairs in data/<br/>"
         "[ ] Load trainable policy (--grad-ckpt) + frozen BF16 ref (615 MB)<br/>"
         "[ ] Train 1 epoch (beta=0.1, lr=5e-6) watching reward margin<br/>"
         "[ ] Confirm held-out preference accuracy &gt; 65% without collapse<br/>"
         "[ ] Run 20-prompt blind A/B test vs Track 5 SFT baseline"),
        ("Track 8 · reasoning_grpo_322m [PLANNED]", CORAL, TINT_CORAL,
         "<b>Target:</b> <font name='Mono'>checkpoints/reasoning_grpo_322m/best.pt</font> (+15% p@1)<br/>"
         "[ ] Prepare 5k–10k verifiable math/logic problems + 500 eval set<br/>"
         "[ ] Build deterministic &lt;think&gt;/&lt;answer&gt; Python reward verifier<br/>"
         "[ ] Measure pre-RL baseline pass@1 on held-out 500 problems<br/>"
         "[ ] Run GRPO (G=4–8 KV-cached rollouts, beta_kl=0.04, no critic)<br/>"
         "[ ] Confirm &gt;= +15% relative pass@1 gain &amp; clean reasoning traces"),
        ("Track 9 · moe_sparse_600m [PLANNED]", CORAL, TINT_CORAL,
         "<b>Target:</b> <font name='Mono'>checkpoints/moe_sparse_600m/best.pt</font> (val &lt;= 2.95)<br/>"
         "[ ] Build 8-expert Top-2 router + aux balance loss in modern_moe/<br/>"
         "[ ] Pass router unit tests &amp; 3-step VRAM preflight (&lt;14.5 GB)<br/>"
         "[ ] Reuse data/fineweb_322m/ (2.50B BPE tokens, zero extra disk)<br/>"
         "[ ] Verify all 8 experts stay balanced (8%–18% token share)<br/>"
         "[ ] Compare val_loss vs dense fineweb_322m at matched tokens"),
        ("Track 10 · quant_serve_322m [PLANNED]", EMERALD, TINT_GREEN,
         "<b>Target:</b> <font name='Mono'>sft_322m_q4_k_m.gguf</font> (~200 MB, &gt;120 tok/s)<br/>"
         "[ ] Benchmark BF16 baseline (WikiText-2, HellaSwag, ARC-E, PIQA)<br/>"
         "[ ] Export &amp; verify Symon SafeTensors (`SymonForCausalLM`, diff &lt; 1e-4)<br/>"
         "[ ] Quantize to Q8_0 (~340 MB) &amp; Q4_K_M (~200 MB) GGUF<br/>"
         "[ ] Verify delta-ppl &lt; 0.15 (Q8) / &lt; 0.50 (Q4) into eval_report.json<br/>"
         "[ ] Serve local OpenAI HTTP API &amp; connect browser/MCP client!"),
    ]
    story.extend(build_checklist_grid(cards_p4))

    doc.build(story)
    print(f"SUCCESS: Wrote {OUT_PDF} ({OUT_PDF.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    build_pdf()
