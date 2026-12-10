#!/usr/bin/env python3
"""
Generate the single-page A2 Landscape Imager + Vision brief PDF:
  training/docs/Symon_Imager_Vision_Roadmap_and_Plan.pdf

Reflects the REV 03 10-model Visual Systems roadmap, shared Symon Core
checkpoint/SafeTensors reuse (SymonVisionStem + Diffusion VAE/UNet Core),
ASAP priority build queue (#1 Sticker -> #2 Upscale -> #3 Generate -> #4 Restyle),
controlled CUDA BF16 + channels_last optimizations, and strict commercial
exclusions (zero MVTec data). Mirrors automatically to iCloud.

Usage:
  .venv/bin/python training/docs/build_visual_brief_pdf.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from html import escape
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
TRAINING_ROOT = DOCS_DIR.parent
OUT_PDF = DOCS_DIR / "Symon_Imager_Vision_Roadmap_and_Plan.pdf"
ICLOUD_PDF = Path("/home/google/icloud/Symon_Imager_Vision_Roadmap_and_Plan.pdf")


def _find_chromium() -> str:
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("Chromium/Chrome binary is required to render A2 PDF.")


COLUMNS = [
    {
        "num": "01",
        "name": "Symon-Restore",
        "sub": "IMAGE -> IMAGE",
        "col_cls": "",
        "ref": "NAFNet",
        "hf": "https://huggingface.co/opencv/deblurring_nafnet",
        "job": "Recover real detail",
        "io": "Noisy/blurred photo -> cleaner photo",
        "arch": "20-40M residual CNN / NAF-UNet (no diffusion)",
        "engine": "vision_cnn",
        "core": "Loads/updates SymonVisionStem (symon_vision_core.safetensors)",
        "data": "Owned clean photos + camera noise/blur; split by physical object",
        "eval": "Reduce noise without erasing defects; preserve edges & printed digits",
        "disk": "40-80 MB FP16/BF16",
        "vram": "2-4 GiB (probe budget)",
        "wave": ("WAVE A · P5", "ok"),
    },
    {
        "num": "02",
        "name": "Symon-Upscale",
        "sub": "IMAGE -> 2x IMAGE",
        "col_cls": "col-focus",
        "ref": "Real-ESRGAN x2plus",
        "hf": "https://huggingface.co/ai-forever/Real-ESRGAN",
        "job": "Increase resolution (ASAP #2)",
        "io": "Low-res image -> crisp 2x image",
        "arch": "20-80M PixelShuffle 2x SR CNN (deterministic 1-pass)",
        "engine": "vision_cnn",
        "core": "ASAP #2 warm-starts from Sticker symon_vision_core.safetensors",
        "data": "High-res owned originals paired with downsampled + blurred LR",
        "eval": "Beat bicubic; reject changed serial numbers & fabricated texture",
        "disk": "40-160 MB FP16/BF16",
        "vram": "2-5 GiB (probe budget)",
        "wave": ("ASAP #2 · WAVE B", "focus"),
    },
    {
        "num": "03",
        "name": "Symon-Sticker",
        "sub": "IMAGE -> PNG",
        "col_cls": "col-live",
        "ref": "BiRefNet-lite",
        "hf": "https://huggingface.co/ZhengPeng7/BiRefNet_lite",
        "job": "Cut out subject (ASAP #1)",
        "io": "Photo -> transparent RGBA PNG + outline",
        "arch": "20-120M seg + alpha matte; deterministic outline post-process",
        "engine": "vision_cnn",
        "core": "ASAP #1 primary CNN trainer -> exports symon_vision_core.safetensors",
        "data": "Owned photos + masks/soft edges; hold out hair, cables, clutter",
        "eval": "Boundary IoU & clean alpha; preserve original foreground colors",
        "disk": "40-240 MB FP16/BF16",
        "vram": "2-4 GiB (probe budget)",
        "wave": ("ASAP #1 · WAVE A", "live"),
    },
    {
        "num": "04",
        "name": "Symon-Generate",
        "sub": "TEXT -> IMAGE",
        "col_cls": "col-focus",
        "ref": "Stable Diffusion v1",
        "hf": "https://huggingface.co/CompVis/stable-diffusion-v1-4",
        "job": "Create new image (ASAP #3)",
        "io": "Short text prompt -> original picture",
        "arch": "200-500M text encoder + latent UNet denoiser + ConvVAE",
        "engine": "latent_diffusion",
        "core": "ASAP #3 Diffusion trainer -> exports symon_vae_core + symon_unet_core",
        "data": "Licensed or first-party captioned images; narrow scene class first",
        "eval": "Prompt adherence on unseen pairs; diversity & memorization checks",
        "disk": "400-1,000 MB FP16/BF16",
        "vram": "6-12 GiB (probe budget)",
        "wave": ("ASAP #3 · WAVE C", "focus"),
    },
    {
        "num": "05",
        "name": "Symon-Restyle",
        "sub": "IMAGE -> IMAGE",
        "col_cls": "col-focus",
        "ref": "ControlNet",
        "hf": "https://huggingface.co/lllyasviel/sd-controlnet-canny",
        "job": "Redraw style (ASAP #4)",
        "io": "Source photo -> fixed visual style preset (no text needed v1)",
        "arch": "150-350M image-conditioned latent diffusion + Sobel edge control",
        "engine": "latent_diffusion",
        "core": "ASAP #4 inherits symon-generate VAE + UNet core .safetensors",
        "data": "Paired source/reference renders from owned assets & transforms",
        "eval": "Same silhouette & pose correlation; blind style check on unseen subjects",
        "disk": "300-700 MB FP16/BF16",
        "vram": "6-10 GiB (probe budget)",
        "wave": ("ASAP #4 · WAVE C", "focus"),
    },
    {
        "num": "06",
        "name": "Symon-Repair",
        "sub": "MASKED -> IMAGE",
        "col_cls": "",
        "ref": "SD Inpainting",
        "hf": "https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-inpainting",
        "job": "Fill selected region",
        "io": "Photo + mask -> plausible fill; copy unmasked pixels back",
        "arch": "100-300M mask-conditioned latent UNet + deterministic byte composite",
        "engine": "latent_diffusion",
        "core": "Inherits symon_vae_core + symon_unet_core .safetensors",
        "data": "Owned clean images + synthetic scratches, holes & occlusions",
        "eval": "Outside mask strictly bit-identical; inside quality on unseen holes",
        "disk": "200-600 MB FP16/BF16",
        "vram": "5-10 GiB (probe budget)",
        "wave": ("WAVE C · P9", "warn"),
    },
    {
        "num": "07",
        "name": "Symon-Read",
        "sub": "IMAGE -> TEXT",
        "col_cls": "",
        "ref": "PP-OCRv5 mobile",
        "hf": "https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_safetensors",
        "job": "Read exact characters",
        "io": "Nameplate/doc crop -> literal text, confidence & location",
        "arch": "10-60M CNN + BiGRU CTC recognizer (not an LLM)",
        "engine": "vision_cnn",
        "core": "Warm-starts from symon_vision_core.safetensors",
        "data": "Synthetic & owned labels with glare/tilt/wear; hold out templates",
        "eval": "Exact-string acc; flag uncertain digits instead of autocompleting",
        "disk": "20-120 MB FP16/BF16",
        "vram": "1-3 GiB (probe budget)",
        "wave": ("WAVE A · P6", "ok"),
    },
    {
        "num": "08",
        "name": "Symon-Describe",
        "sub": "IMAGE -> TEXT",
        "col_cls": "",
        "ref": "SmolVLM-256M",
        "hf": "https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct",
        "job": "Explain what is visible",
        "io": "Image -> grounded caption/Q&A + explicit unanswerable abstain",
        "arch": "120-360M vision patch encoder + compact text decoder",
        "engine": "multimodal_omni",
        "core": "Aligned with Symon-322M causal decoder trunk (vlm_describe.py)",
        "data": "Owned images with grounded captions, Q&A & unanswerable cases",
        "eval": "Score grounded facts; reject invented labels, objects & readings",
        "disk": "240-720 MB FP16/BF16",
        "vram": "3-8 GiB (probe budget)",
        "wave": ("WAVE C · P10", "warn"),
    },
    {
        "num": "09",
        "name": "Symon-Inspect",
        "sub": "IMAGE -> MAP",
        "col_cls": "",
        "ref": "PatchCore (No MVTec)",
        "hf": "",
        "job": "Flag unusual regions",
        "io": "Machine image -> defect heatmap (fixed threshold, no auto-pass)",
        "arch": "10-80M CNN patch anomaly encoder; single part type first",
        "engine": "vision_cnn",
        "core": "Warm-starts from symon_vision_core.safetensors",
        "data": "Owned good parts + defect pairs by batch (MVTec BLOCKED in code)",
        "eval": "Report missed defects & false rejects at fixed threshold; auto_pass=False",
        "disk": "20-160 MB FP16/BF16",
        "vram": "2-4 GiB (probe budget)",
        "wave": ("WAVE B · P7", "risk"),
    },
    {
        "num": "10",
        "name": "Symon-Compare",
        "sub": "2 IMAGES -> MAP",
        "col_cls": "",
        "ref": "ChangeFormer",
        "hf": "https://huggingface.co/HZDR-FWGEL/UCD-MNCD256-ChangeFormer",
        "job": "Find what changed",
        "io": "Reference + new view -> aligned change map & alignment status",
        "arch": "20-100M Siamese encoder + affine aligner + difference decoder",
        "engine": "vision_cnn",
        "core": "Warm-starts from symon_vision_core.safetensors",
        "data": "Owned before/after views with labeled changes & lighting nuisances",
        "eval": "Ignore lighting/pose drift; mark failed alignment explicitly",
        "disk": "40-200 MB FP16/BF16",
        "vram": "2-5 GiB (probe budget)",
        "wave": ("WAVE B · P8", "ok"),
    },
]

ROW_SPECS = [
    ("Closest Reference", "ref", True),
    ("Job / Priority", "job", False),
    ("Input -> Output", "io", False),
    ("Architecture Target", "arch", False),
    ("Shared Engine", "engine", False),
    ("Symon Core Reuse", "core", False),
    ("Owned Training Data", "data", False),
    ("Held-Out Proof Gate", "eval", False),
    ("Disk / VRAM Budget", "disk_vram", False),
    ("Build Wave & Order", "wave", False),
]


def _render_html() -> str:
    cols_header = "\n".join(
        f'<th class="mcol {c["col_cls"]}"><div class="m-num">{c["num"]} {escape(c["name"])}</div>'
        f'<div class="m-sub">{escape(c["sub"])}</div></th>'
        for c in COLUMNS
    )
    rows_html_parts = []
    for label, key, is_ref in ROW_SPECS:
        cells = []
        for c in COLUMNS:
            cls = c["col_cls"]
            if is_ref:
                inner = (
                    f'<a href="{escape(c["hf"])}">{escape(c["ref"])}</a>'
                    if c["hf"]
                    else escape(c["ref"])
                )
                cells.append(f'<td class="mono-sm {cls}">{inner}</td>')
            elif key == "wave":
                txt, badge_cls = c["wave"]
                cells.append(f'<td class="{cls}"><span class="vbadge {badge_cls}">{escape(txt)}</span></td>')
            elif key == "disk_vram":
                cells.append(f'<td class="{cls}">{escape(c["disk"])}<br>{escape(c["vram"])}</td>')
            else:
                cells.append(f'<td class="{cls}">{escape(c[key])}</td>')
        rows_html_parts.append(f'<tr><th class="rlabel">{escape(label)}</th>{"".join(cells)}</tr>')

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Symon Imager + Vision Roadmap and Core Reuse Plan (REV 03)</title>
<style>
  @page {{ size: 594mm 420mm; margin: 9mm 10mm 8mm 10mm; }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ font-family: "DejaVu Sans", "Cantarell", Arial, sans-serif; color: #16181d; background: #ffffff; font-size: 7.45pt; line-height: 1.24; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  .sheet {{ width: 100%; }}
  .hdr {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 1.6pt solid #16181d; padding-bottom: 2.8mm; margin-bottom: 3.5mm; }}
  .kicker {{ font-size: 7.2pt; font-weight: 700; letter-spacing: 0.11em; text-transform: uppercase; color: #0b6966; margin-bottom: 1mm; }}
  h1 {{ font-size: 19pt; line-height: 1.08; font-weight: 700; color: #111317; margin-bottom: 1.1mm; }}
  .subtitle {{ font-size: 8.4pt; color: #3a404a; }}
  .pill-top {{ border: 1.3pt solid #0b6966; background: #eef8f7; color: #0b6966; font-weight: 700; font-size: 7.5pt; letter-spacing: 0.05em; padding: 2mm 4mm; text-transform: uppercase; white-space: nowrap; }}
  .top-cards {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6mm; margin-bottom: 3.8mm; }}
  .card3 {{ border-left: 1.5pt solid #d0d6de; padding-left: 3.5mm; }}
  .card3:first-child {{ border-left: none; padding-left: 0; }}
  .card3 h2 {{ font-size: 8.8pt; font-weight: 700; color: #111317; margin-bottom: 1.2mm; }}
  .card3 p {{ margin-bottom: 1.1mm; font-size: 7.3pt; line-height: 1.24; color: #262b33; }}
  .sec-bar {{ display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 1.8mm; }}
  .sec-bar h2 {{ font-size: 8.4pt; font-weight: 700; letter-spacing: 0.07em; text-transform: uppercase; color: #16181d; }}
  .sec-note {{ font-size: 7.1pt; color: #4f5763; }}
  table.matrix {{ width: 100%; border-collapse: collapse; table-layout: fixed; margin-bottom: 3.8mm; }}
  table.matrix th, table.matrix td {{ border: 0.65pt solid #c8cfd8; padding: 1.35mm 1.65mm; vertical-align: top; text-align: left; word-wrap: break-word; overflow-wrap: anywhere; }}
  table.matrix thead th {{ background: #1d2530; color: #ffffff; border-color: #1d2530; padding: 1.7mm 1.65mm; }}
  table.matrix thead th.rhead {{ width: 8.8%; font-size: 7pt; text-transform: uppercase; letter-spacing: 0.05em; }}
  table.matrix thead th.mcol {{ width: 9.12%; }}
  table.matrix thead th.col-focus {{ background: #0b6966; border-color: #0b6966; }}
  table.matrix thead th.col-live {{ background: #154f7a; border-color: #154f7a; }}
  .m-num {{ font-size: 7.35pt; font-weight: 700; line-height: 1.15; }}
  .m-sub {{ font-size: 6.5pt; opacity: 0.88; margin-top: 0.35mm; }}
  th.rlabel {{ background: #f2f5f8; font-weight: 700; font-size: 6.9pt; color: #1d2530; }}
  tbody td {{ font-size: 6.8pt; line-height: 1.18; color: #1e232a; }}
  tbody tr:nth-child(even) td {{ background: #fafbfc; }}
  tbody td.col-focus {{ background: #f0faf8 !important; border-left: 1.1pt solid #0b6966; border-right: 1.1pt solid #0b6966; }}
  tbody td.col-live {{ background: #f1f6fb !important; border-left: 1.1pt solid #154f7a; border-right: 1.1pt solid #154f7a; }}
  td.mono-sm, td.mono-sm a {{ font-family: "DejaVu Sans Mono", monospace; font-size: 6.25pt; color: #0b5a8a; text-decoration: none; }}
  .vbadge {{ display: inline-block; font-size: 6.25pt; font-weight: 700; padding: 0.45mm 1.2mm; border-radius: 2pt; border: 0.7pt solid transparent; }}
  .vbadge.ok {{ background: #e8f7ee; color: #0e6537; border-color: #8fd1ab; }}
  .vbadge.focus {{ background: #0b6966; color: #ffffff; border-color: #0b6966; }}
  .vbadge.live {{ background: #154f7a; color: #ffffff; border-color: #154f7a; }}
  .vbadge.warn {{ background: #fff6e0; color: #8a5100; border-color: #e4bd68; }}
  .vbadge.risk {{ background: #fdecec; color: #9c1f1f; border-color: #e29999; }}
  .bot-title {{ font-size: 8.4pt; font-weight: 700; letter-spacing: 0.07em; text-transform: uppercase; color: #16181d; margin-bottom: 2mm; }}
  .bot-cards {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 5.5mm; margin-bottom: 3.5mm; }}
  .box {{ border: 0.8pt solid #b8c1ce; border-top: 2.1pt solid #1d2530; background: #f8fafc; padding: 2.3mm 2.8mm; }}
  .box h3 {{ font-size: 7.9pt; font-weight: 700; color: #111317; margin-bottom: 1.1mm; }}
  .box p {{ font-size: 6.95pt; line-height: 1.24; color: #262b33; margin-bottom: 0.9mm; }}
  code {{ font-family: "DejaVu Sans Mono", monospace; font-size: 6.5pt; background: #edf1f6; padding: 0.1mm 0.8mm; border-radius: 1.5pt; }}
  .ftr {{ display: flex; justify-content: space-between; border-top: 0.9pt solid #8a94a2; padding-top: 1.6mm; font-size: 6.8pt; color: #4f5763; }}
  .ftr strong {{ color: #16181d; }}
</style>
</head>
<body>
<div class="sheet">
  <div class="hdr">
    <div>
      <div class="kicker">SyMoNeuRaL / Visual Systems Roadmap (REV 03) · Equal Priority Alongside LLM Lineup · Dec 10, 2026</div>
      <h1>Symon Imager + Vision Roadmap &amp; Shared Core Architecture</h1>
      <div class="subtitle">10 First-Party Models for RTX 5070 Ti (16.3 GiB sm_120) · ASAP Queue: <strong>Sticker #1 &rarr; Upscale #2 &rarr; Generate #3 &rarr; Restyle #4</strong> · Reference weights NOT bundled · Mirrored to iCloud.</div>
    </div>
    <div class="pill-top">Shared Symon Core .safetensors · Controlled BF16 Optimizations</div>
  </div>

  <div class="top-cards">
    <div class="card3">
      <h2>01 Priority ASAP Order &amp; Equal Standing with LLMs</h2>
      <p><strong>Same Watchdog Discipline:</strong> Imager+Vision tracks carry equal architectural priority alongside the LLM lineup without interrupting active LLM runs (<code>first_party_overnight_v2</code> stays sole GPU owner until Stage 9 completes; <code>imager_asap_v1</code> queues cleanly afterward).</p>
      <p><strong>ASAP #1&ndash;#4 Sequence:</strong> Build <code>symon-sticker</code> (#1) &rarr; <code>symon-upscale</code> (#2) &rarr; <code>symon-generate</code> (#3) &rarr; <code>symon-restyle</code> (#4) first using shared core weights and controlled CUDA optimizations.</p>
    </div>
    <div class="card3">
      <h2>02 Shared Symon Core Checkpoints (.safetensors)</h2>
      <p><strong>CNN Trunk (<code>SymonVisionStem</code>):</strong> All 6 <code>vision_cnn</code> models share an identical multi-scale stem exported as <code>symon_vision_core.safetensors</code>. Training <code>symon-sticker</code> (#1) immediately warm-starts <code>symon-upscale</code> (#2), <code>restore</code>, <code>read</code>, <code>inspect</code>, and <code>compare</code>.</p>
      <p><strong>Diffusion Core (<code>Symon-VAE</code> + <code>Symon-UNet</code>):</strong> Training <code>symon-generate</code> (#3) exports reusable <code>symon_vae_core.safetensors</code> + <code>symon_unet_core.safetensors</code> consumed directly by <code>symon-restyle</code> (#4) and <code>symon-repair</code>.</p>
    </div>
    <div class="card3">
      <h2>03 Controlled Optimizations (No Shortcuts) &amp; Commercial Hygiene</h2>
      <p><strong>Zero Shortcuts:</strong> Every model keeps its real REV 03 held-out proof gate (<code>bicubic</code> compare, boundary alpha, uncertain digit abstention, bit-identical unmasked bytes, <code>auto_pass=False</code> anomaly threshold). Speedups use controlled PyTorch paths: <code>BF16</code> autocast, <code>channels_last</code> NHWC, TF32, fused AdamW, optional <code>torch.compile</code>.</p>
      <p><strong>Commercial Exclusions:</strong> <code>enforce_commercial_dataset_policy()</code> hard-blocks MVTec benchmark data on <code>symon-inspect</code>; all training uses unified <code>.venv</code> (<code>torch + Pillow + safetensors</code>) with zero GPL dependencies.</p>
    </div>
  </div>

  <div class="sec-bar">
    <h2>10 Visual Systems Models — Symon Imager (01&ndash;06) &amp; Symon Vision (07&ndash;10)</h2>
    <span class="sec-note">Blue = ASAP #1 Core CNN Seeder (Sticker) · Teal = ASAP #2/#3/#4 Core Reuse Priorities (Upscale, Generate, Restyle) · ~1.34&ndash;3.98 GB combined FP16/BF16 weights across all 10 models.</span>
  </div>

  <table class="matrix">
    <thead>
      <tr>
        <th class="rhead">Workflow Dimension</th>
        {cols_header}
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html_parts)}
    </tbody>
  </table>

  <div class="bot-title">Repo Integration, Watchdog Scheduling &amp; Per-Model Commissioning Flow</div>
  <div class="bot-cards">
    <div class="box">
      <h3>Unified Engine &amp; <code>.venv</code> Integration</h3>
      <p><strong>3 Shared Visual Engines:</strong> <code>training/engines/vision_cnn/</code> (6 models), <code>training/engines/latent_diffusion/</code> (3 models), and <code>training/engines/multimodal_omni/vlm_describe.py</code> (Symon-Describe VLM) run natively in root <code>.venv</code>.</p>
      <p><strong>Registry &amp; UI:</strong> Registered in <code>training/registry.json</code> (20 models total), scannable via <code>/portal/advanced/</code>, <code>/administration/models/</code>, and per-model live monitors <code>/portal/models/symon-&lt;name&gt;/</code>.</p>
    </div>
    <div class="box">
      <h3>Uniform Docs &amp; CLI Scripts</h3>
      <p><strong>Mirror of LLM Layout:</strong> Every model has <code>training/symon-&lt;id&gt;/{{recipe.json,README.md}}</code>, <code>docs/symon-&lt;id&gt;.md</code>, and 5 CLI scripts <code>scripts/symon-&lt;id&gt;/01..05.sh</code> dispatching through shared <code>scripts/lib/model_ops.sh</code>.</p>
      <p><strong>Safe CPU Dry-Checks:</strong> Set <code>SYMON_TRAINING_DEVICE=cpu</code> to run <code>03_train.sh check</code> or <code>make visual-check</code> anytime without touching active LLM GPU runs.</p>
    </div>
    <div class="box">
      <h3>Queued GPU Execution (<code>imager_asap_v1</code>)</h3>
      <p><strong>After <code>first_party_overnight_v2</code> finishes:</strong> Launch <code>scripts/symon_watchdog.py --pipeline imager_asap_v1</code> to run Sticker (#1) &rarr; Upscale (#2) &rarr; Generate (#3) &rarr; Restyle (#4) with thermal pause, auto-resume, and MinIO push.</p>
      <p><strong>Commissioning Gate:</strong> Enable models in <code>/administration/models/</code> only after CUDA BF16 training &amp; <code>runs/held_out_eval.json</code> metrics pass on real owned images.</p>
    </div>
  </div>

  <div class="ftr">
    <span><strong>SYMON / VISUAL SYSTEMS REV 03</strong> · Reference weights excluded · Owned data only · No benchmark pass claims until measured on RTX 5070 Ti CUDA.</span>
    <span><strong>A2 LANDSCAPE | 20 MODELS UNIFIED | DEC 10, 2026</strong></span>
  </div>
</div>
</body>
</html>
"""


def main() -> None:
    chromium = _find_chromium()
    OUT_PDF.parent.mkdir(parents=True, exist_ok=True)
    html_str = _render_html()
    with tempfile.TemporaryDirectory(prefix="symon-vis-brief-") as td:
        td_path = Path(td)
        html_path = td_path / "visual_brief.html"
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
        clean_env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        res = subprocess.run(cmd, env=clean_env, capture_output=True, text=True, timeout=60)
        if res.returncode != 0 or not OUT_PDF.is_file():
            raise RuntimeError(f"Chromium PDF render failed:\n{res.stdout}\n{res.stderr}")
    info = subprocess.run(["pdfinfo", str(OUT_PDF)], capture_output=True, text=True, check=True).stdout
    print(f"Generated {OUT_PDF} ({OUT_PDF.stat().st_size} bytes)")
    for line in info.splitlines():
        if line.startswith(("Pages:", "Page size:", "File size:")):
            print(" ", line)
    assert "Pages: 1" in " ".join(info.split()), f"Expected 1-page A2 PDF, got:\n{info}"
    if ICLOUD_PDF.parent.is_dir():
        shutil.copyfile(OUT_PDF, ICLOUD_PDF)
        print(f"Mirrored to iCloud -> {ICLOUD_PDF} ({ICLOUD_PDF.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
