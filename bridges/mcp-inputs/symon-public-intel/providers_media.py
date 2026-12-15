"""
bridges/mcp-inputs/symon-public-intel/providers_media.py
==========================================================
Image & multimedia keyless intelligence (CPU-offloaded + local GPU handoff metadata):
  - Wikimedia Commons public domain / CC media search
  - Openverse public-domain & Creative Commons image catalog
  - NASA Image & Video Library
  - EXIF / PNG tEXt / image dimension & ffprobe media inspection (SSRF-safe)
  - Deterministic SVG Sigil / sticker composition (zero GPU load)
  - Sandboxed ImageMagick / FFmpeg CPU transform (requires explicit confirmation)
"""

from __future__ import annotations

import html
import io
import json
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

from common import (
    safe_fetch_bytes,
    safe_fetch_json,
    sanitize_text,
    utc_now_iso,
)

SANDBOX_MEDIA_DIR = Path("/tmp/symon-public-sandbox")


def public_media_search(query: str, source: str = "all", limit: int = 4) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lim = max(1, min(int(limit or 4), 8))
    src = (source or "all").strip().lower()
    out: dict[str, Any] = {"query": q, "retrieved_at_utc": utc_now_iso(), "citations": []}

    if src in ("all", "openverse"):
        ov_u = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({"q": q, "page_size": lim})
        try:
            ov, _ = safe_fetch_json(ov_u, timeout=10.0)
            ov_items = []
            for r in (ov.get("results") or [])[:lim]:
                u = str(r.get("foreign_landing_url") or r.get("url") or "")
                ov_items.append(
                    {
                        "title": sanitize_text(str(r.get("title") or ""), 160),
                        "image_url": r.get("url"),
                        "thumbnail": r.get("thumbnail"),
                        "creator": sanitize_text(str(r.get("creator") or ""), 100),
                        "license": r.get("license"),
                        "license_version": r.get("license_version"),
                        "source_url": u,
                    }
                )
                if u:
                    out["citations"].append(u)
            out["openverse"] = ov_items
        except Exception as exc:
            out["openverse_error"] = str(exc)

    if src in ("all", "wikimedia"):
        wm_u = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(
            {
                "action": "query",
                "generator": "search",
                "gsrsearch": q,
                "gsrnamespace": 6,
                "gsrlimit": lim,
                "prop": "imageinfo",
                "iiprop": "url|size|extmetadata",
                "format": "json",
            }
        )
        try:
            wm, _ = safe_fetch_json(wm_u, timeout=10.0)
            pages = (wm.get("query") or {}).get("pages") or {}
            wm_items = []
            for p in list(pages.values())[:lim]:
                ii = (p.get("imageinfo") or [{}])[0]
                ext = ii.get("extmetadata") or {}
                f_url = ii.get("descriptionurl") or ii.get("url") or ""
                wm_items.append(
                    {
                        "title": p.get("title"),
                        "image_url": ii.get("url"),
                        "width": ii.get("width"),
                        "height": ii.get("height"),
                        "license": ((ext.get("LicenseShortName") or {}).get("value") or ""),
                        "page_url": f_url,
                    }
                )
                if f_url:
                    out["citations"].append(f_url)
            out["wikimedia_commons"] = wm_items
        except Exception as exc:
            out["wikimedia_error"] = str(exc)

    if src in ("all", "nasa"):
        ns_u = "https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"q": q, "media_type": "image"})
        try:
            ns, _ = safe_fetch_json(ns_u, timeout=10.0)
            items = []
            for it in ((ns.get("collection") or {}).get("items") or [])[:lim]:
                d0 = (it.get("data") or [{}])[0]
                links = it.get("links") or []
                thumb = links[0].get("href") if links else ""
                nid = d0.get("nasa_id") or ""
                detail_u = f"https://images.nasa.gov/details/{urllib.parse.quote(str(nid))}" if nid else thumb
                items.append(
                    {
                        "nasa_id": nid,
                        "title": sanitize_text(str(d0.get("title") or ""), 160),
                        "date_created": d0.get("date_created"),
                        "center": d0.get("center"),
                        "thumbnail_url": thumb,
                        "license": "NASA Public Domain Media",
                        "url": detail_u,
                    }
                )
                if detail_u:
                    out["citations"].append(detail_u)
            out["nasa_imagery"] = items
        except Exception as exc:
            out["nasa_error"] = str(exc)

    return out


def media_metadata_inspect(image_url: str) -> dict[str, Any]:
    """Safely download bounded public image bytes on CPU and extract EXIF/dimensions/PNG text."""
    from PIL import Image, ExifTags  # type: ignore

    raw, ctype, final_u = safe_fetch_bytes(image_url, timeout=12.0, max_bytes=4_000_000)
    with Image.open(io.BytesIO(raw)) as im:
        exif_clean: dict[str, Any] = {}
        try:
            raw_exif = im.getexif()
            for tag_id, val in list(raw_exif.items())[:24]:
                tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
                exif_clean[str(tag_name)] = sanitize_text(str(val), 180)
        except Exception:
            pass
        info_meta = {
            k: sanitize_text(str(v), 180)
            for k, v in (im.info or {}).items()
            if isinstance(v, (str, int, float)) and k != "icc_profile"
        }
        return {
            "url": final_u,
            "content_type": ctype,
            "bytes": len(raw),
            "format": im.format,
            "mode": im.mode,
            "width": im.width,
            "height": im.height,
            "exif": exif_clean,
            "metadata": info_meta,
            "citations": [final_u],
            "retrieved_at_utc": utc_now_iso(),
        }


_HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def svg_sigil_compose(
    label: str = "SYMON 27B",
    subtitle: str = "CPU VECTOR SIGIL",
    accent_hex: str = "#D97757",
    shape: str = "hex",
) -> dict[str, Any]:
    """Generate a deterministic, crisp vector SVG sigil/sticker entirely on CPU (0 GPU tokens)."""
    txt = html.escape(sanitize_text(label, 24) or "SYMON")
    sub = html.escape(sanitize_text(subtitle, 32) or "SIGIL")
    raw_accent = (accent_hex or "").strip()
    accent = raw_accent if _HEX_COLOR_RE.fullmatch(raw_accent) else "#D97757"
    if shape == "circle":
        frame = f'<circle cx="128" cy="128" r="108" fill="#141416" stroke="{accent}" stroke-width="6"/>'
    else:
        frame = (
            f'<polygon points="128,16 226,72 226,184 128,240 30,184 30,72" '
            f'fill="#141416" stroke="{accent}" stroke-width="6" stroke-linejoin="round"/>'
        )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256" role="img">'
        + frame
        + f'<circle cx="128" cy="128" r="68" fill="none" stroke="{accent}" stroke-opacity="0.35" stroke-width="2" stroke-dasharray="6 5"/>'
        + f'<text x="128" y="124" text-anchor="middle" fill="#F4F4F5" font-family="system-ui,sans-serif" font-size="22" font-weight="700">{txt}</text>'
        + f'<text x="128" y="152" text-anchor="middle" fill="{accent}" font-family="monospace" font-size="11" letter-spacing="1.5">{sub}</text>'
        + "</svg>"
    )
    return {
        "ok": True,
        "format": "image/svg+xml",
        "cpu_offloaded": True,
        "svg": svg,
        "retrieved_at_utc": utc_now_iso(),
    }


def media_toolchain_status() -> dict[str, Any]:
    """Report CPU ImageMagick + FFmpeg availability & sandbox bounds (read-only status probe)."""
    SANDBOX_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    tools: dict[str, str] = {}
    for cmd in ("/usr/bin/ffmpeg", "/usr/bin/ffprobe", "/usr/bin/convert", "/usr/bin/magick", "/usr/bin/identify"):
        if Path(cmd).is_file():
            try:
                out = subprocess.run([cmd, "-version"], capture_output=True, text=True, timeout=3, check=False)
                tools[Path(cmd).name] = (out.stdout or out.stderr).splitlines()[0][:120]
            except Exception:
                tools[Path(cmd).name] = "installed"
    return {
        "sandbox_dir": str(SANDBOX_MEDIA_DIR),
        "tools": tools,
        "local_gpu_pipeline": "SSD-1B-A1111 + sdxl.vae (/api/images/generate)",
        "retrieved_at_utc": utc_now_iso(),
    }
