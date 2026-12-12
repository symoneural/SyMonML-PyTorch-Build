#!/usr/bin/env python3
"""
Generate crisp, opaque 1024x1024 iOS App Store icons and SVG master emblems
for SyMoNeuRaL / Symon Says LLC App Factory targets using Pillow.

Opaque RGB output satisfies Apple App Store Review & xtool icon requirements
(zero alpha channel in 1024x1024 AppIcon PNGs).
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
from PIL import Image, ImageDraw


PALETTES = {
    "sigilcraft": {
        "bg_top": (23, 23, 21),
        "bg_bottom": (34, 34, 30),
        "primary": (45, 190, 96),     # Symon Emerald #2DBE60
        "accent": (229, 160, 60),     # Symon Amber #E5A03C
        "fg": (236, 234, 228),        # Warm Off-White #ECEAE4
    },
    "specbench": {
        "bg_top": (21, 24, 28),
        "bg_bottom": (30, 34, 38),
        "primary": (229, 160, 60),    # Precision Brass/Amber
        "accent": (45, 190, 96),      # Live Emerald
        "fg": (236, 234, 228),
    },
    "promptvault": {
        "bg_top": (22, 23, 22),
        "bg_bottom": (35, 38, 34),
        "primary": (45, 190, 96),
        "accent": (110, 200, 175),
        "fg": (236, 234, 228),
    },
    "focusledger": {
        "bg_top": (25, 22, 20),
        "bg_bottom": (42, 34, 28),
        "primary": (229, 160, 60),
        "accent": (45, 190, 96),
        "fg": (236, 234, 228),
    },
    "localpulse": {
        "bg_top": (19, 23, 25),
        "bg_bottom": (28, 35, 38),
        "primary": (45, 190, 96),
        "accent": (88, 175, 230),
        "fg": (236, 234, 228),
    },
    "fieldsnap": {
        "bg_top": (24, 24, 22),
        "bg_bottom": (38, 36, 32),
        "primary": (229, 160, 60),
        "accent": (236, 234, 228),
        "fg": (236, 234, 228),
    },
}


def _lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(3))


def generate_icon(theme: str, out_png: Path, out_svg: Path | None = None, size: int = 1024) -> None:
    pal = PALETTES.get(theme.lower(), PALETTES["sigilcraft"])
    img = Image.new("RGB", (size, size), pal["bg_top"])
    px = img.load()
    for y in range(size):
        row_col = _lerp_color(pal["bg_top"], pal["bg_bottom"], y / max(size - 1, 1))
        for x in range(size):
            px[x, y] = row_col

    draw = ImageDraw.Draw(img)
    cx, cy = size // 2, size // 2

    # Subtle framing ring + corner precision ticks
    pad = int(size * 0.11)
    ring_w = max(8, size // 64)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=int(size * 0.19),
        outline=(56, 56, 50),
        width=max(4, size // 128),
    )

    if theme.lower() == "sigilcraft":
        # Interlocking sacred-geometry hexagon + inner diamond cutter + amber spark dot
        pts_outer = []
        pts_inner = []
        r1 = size * 0.30
        r2 = size * 0.17
        for i in range(6):
            ang = math.radians(i * 60 - 90)
            pts_outer.append((cx + r1 * math.cos(ang), cy + r1 * math.sin(ang)))
        for i in range(6):
            ang = math.radians(i * 60 - 60)
            pts_inner.append((cx + r2 * math.cos(ang), cy + r2 * math.sin(ang)))
        draw.polygon(pts_outer, outline=pal["primary"], width=int(size * 0.036))
        draw.polygon(pts_inner, outline=pal["fg"], width=int(size * 0.024))
        for pt in pts_outer:
            draw.ellipse([pt[0] - 18, pt[1] - 18, pt[0] + 18, pt[1] + 18], fill=pal["accent"])
        draw.ellipse([cx - 34, cy - 34, cx + 34, cy + 34], fill=pal["primary"])
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
            f'<rect width="1024" height="1024" rx="224" fill="#171715"/>'
            f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x,y in pts_outer)}" fill="none" stroke="#2DBE60" stroke-width="36" stroke-linejoin="round"/>'
            f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x,y in pts_inner)}" fill="none" stroke="#ECEAE4" stroke-width="24" stroke-linejoin="round"/>'
            f'<circle cx="{cx}" cy="{cy}" r="34" fill="#2DBE60"/></svg>\n'
        )
    elif theme.lower() == "specbench":
        # Precision micrometer dial + caliper crossbar + green calibration pip
        r_dial = int(size * 0.29)
        draw.arc(
            [cx - r_dial, cy - r_dial, cx + r_dial, cy + r_dial],
            start=135,
            end=45,
            fill=pal["primary"],
            width=int(size * 0.042),
        )
        # Calibration tick marks
        for step in range(-4, 5):
            ang = math.radians(step * 28 - 90)
            r_in = size * 0.21
            r_out = size * 0.26
            draw.line(
                [
                    (cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)),
                    (cx + r_out * math.cos(ang), cy + r_out * math.sin(ang)),
                ],
                fill=pal["fg"] if step % 2 == 0 else pal["accent"],
                width=max(6, size // 90),
            )
        # Vector caliper needle
        ang_n = math.radians(-42)
        draw.line(
            [(cx, cy), (cx + size * 0.21 * math.cos(ang_n), cy + size * 0.21 * math.sin(ang_n))],
            fill=pal["accent"],
            width=int(size * 0.028),
        )
        draw.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], fill=pal["fg"])
        # Horizontal vernier rule bar
        y_bar = int(cy + size * 0.19)
        draw.rounded_rectangle([cx - 210, y_bar, cx + 210, y_bar + 42], radius=16, fill=pal["primary"])
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
            '<rect width="1024" height="1024" rx="224" fill="#15181C"/>'
            '<circle cx="512" cy="512" r="295" fill="none" stroke="#E5A03C" stroke-width="42" stroke-dasharray="1390 480" stroke-linecap="round"/>'
            '<line x1="512" y1="512" x2="670" y2="370" stroke="#2DBE60" stroke-width="28" stroke-linecap="round"/>'
            '<rect x="302" y="706" width="420" height="42" rx="16" fill="#E5A03C"/>'
            '<circle cx="512" cy="512" r="32" fill="#ECEAE4"/></svg>\n'
        )
    else:
        # Clean concentric dual-orbit geometric glyph for queue apps
        r_a = int(size * 0.29)
        r_b = int(size * 0.18)
        draw.ellipse([cx - r_a, cy - r_a, cx + r_a, cy + r_a], outline=pal["primary"], width=int(size * 0.036))
        draw.ellipse([cx - r_b, cy - r_b, cx + r_b, cy + r_b], outline=pal["fg"], width=int(size * 0.024))
        draw.ellipse([cx - 40, cy - 40, cx + 40, cy + 40], fill=pal["accent"])
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
            f'<rect width="1024" height="1024" rx="224" fill="#171715"/>'
            f'<circle cx="512" cy="512" r="{r_a}" fill="none" stroke="#2DBE60" stroke-width="36"/>'
            f'<circle cx="512" cy="512" r="{r_b}" fill="none" stroke="#ECEAE4" stroke-width="24"/>'
            f'<circle cx="512" cy="512" r="40" fill="#E5A03C"/></svg>\n'
        )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG", optimize=True)
    if out_svg is not None:
        out_svg.parent.mkdir(parents=True, exist_ok=True)
        out_svg.write_text(svg, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", required=True)
    ap.add_argument("--out-png", required=True)
    ap.add_argument("--out-svg")
    args = ap.parse_args()
    generate_icon(args.theme, Path(args.out_png), Path(args.out_svg) if args.out_svg else None)
    print(f"ICON OK: {args.out_png}")


if __name__ == "__main__":
    main()
