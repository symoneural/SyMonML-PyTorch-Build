"""Shared utilities for mounted Google Drive deduplication and archive scanning."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Optional

DEFAULT_MOUNT = Path("/home/google/gdrive")
DEFAULT_RCLONE_CONF = "/home/google/.config/rclone/rclone.conf"
DEFAULT_REMOTE = "gdrive:"
DEFAULT_MIN_FREE_BYTES = 18 * 1024**3  # Keep >= 18 GiB free on /home NVMe

COMPOUND_ARCHIVE_EXTS = {
    ".tar.gz": "tar.gz",
    ".tgz": "tar.gz",
    ".tar.bz2": "tar.bz2",
    ".tbz2": "tar.bz2",
    ".tbz": "tar.bz2",
    ".tar.xz": "tar.xz",
    ".txz": "tar.xz",
    ".tar.zst": "tar.zst",
    ".tzst": "tar.zst",
    ".tar.lz4": "tar.lz4",
    ".tar.lzma": "tar.lzma",
}

SINGLE_ARCHIVE_EXTS = {
    ".zip": "zip",
    ".whl": "zip",
    ".jar": "zip",
    ".apk": "zip",
    ".epub": "zip",
    ".tar": "tar",
    ".7z": "7z",
    ".rar": "rar",
    ".gz": "gz",
    ".bz2": "bz2",
    ".xz": "xz",
    ".zst": "zst",
    ".iso": "iso",
    ".dmg": "dmg",
    ".deb": "deb",
    ".rpm": "rpm",
}


_TAR_RENAMED_RE = re.compile(r"\.tar(?:__[^.]+)?\.(gz|bz2|xz|zst)(?:\.tar)?$", re.IGNORECASE)


def classify_archive(name: str) -> tuple[str, Optional[str]]:
    """Return (extension, archive_type or None) for a filename."""
    low = name.lower()
    for ext, atype in COMPOUND_ARCHIVE_EXTS.items():
        if low.endswith(ext):
            return ext, atype
    m = _TAR_RENAMED_RE.search(low)
    if m:
        return m.group(0), f"tar.{m.group(1)}"
    _, ext = os.path.splitext(low)
    if ext in SINGLE_ARCHIVE_EXTS:
        return ext, SINGLE_ARCHIVE_EXTS[ext]
    return ext, None


def fmt_bytes(num: int | float | None) -> str:
    """Format byte count using IEC binary units."""
    if num is None or num < 0:
        return "-"
    val = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.2f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num} B"


def resolve_mount_path(mount_root: Path, rel_path: str) -> Path:
    """Resolve an rclone relative path under the FUSE mount root."""
    if not rel_path:
        return mount_root
    direct = mount_root / rel_path
    if direct.exists():
        return direct
    # rclone mount translates literal '/' inside Drive object names to U+FF0F
    alt = mount_root / rel_path.replace("／", "/")
    if alt.exists():
        return alt
    return direct


def check_free_space(path: Path = Path("/home/google"), min_free_bytes: int = DEFAULT_MIN_FREE_BYTES) -> int:
    """Raise RuntimeError if free disk space drops below safety threshold."""
    free = shutil.disk_usage(path).free
    if free < min_free_bytes:
        raise RuntimeError(
            f"Safety halt: only {fmt_bytes(free)} free on {path}, below limit {fmt_bytes(min_free_bytes)}"
        )
    return free
