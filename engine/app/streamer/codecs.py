"""Transport sniffing, codec allow-lists, and transcode repair planning for Streamer."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass

_MARKUP_LEADS = (b"<!doctype", b"<html", b"<head", b"<body", b"<?xml", b"<!--", b"<h1", b"<div")
_TEXTY_TYPES = ("application/json", "application/xhtml+xml", "application/xml")

VIDEO_CODECS = frozenset({
    "h264", "hevc", "mpeg2video", "mpeg4", "mpeg1video", "av1", "vp8", "vp9", "vc1", "wmv3",
    "h263", "mjpeg", "theora", "dirac", "msmpeg4v3", "prores", "dvvideo", "rawvideo", "flv1",
})
AUDIO_CODECS = frozenset({
    "aac", "ac3", "eac3", "mp2", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "dts", "truehd",
})

_VIDEO_RE = re.compile(r"Stream #\d+:\d+.*?:\s*Video:\s*([A-Za-z0-9_]+)")
_AUDIO_RE = re.compile(r"Stream #\d+:\d+.*?:\s*Audio:\s*([A-Za-z0-9_]+)")
_LEVEL_RE = re.compile(r"\[(fatal|error|panic|warning|info|verbose|debug|trace)\]")
_DUMP_DONE_RE = re.compile(r"Stream mapping:|Output #\d")

PLAYABLE_VIDEO = frozenset({"h264"})
PLAYABLE_AUDIO = frozenset({"aac", "mp2", "mp3"})


def env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ[name])))
    except (KeyError, ValueError):
        return default


VRAM_FLOOR_MIB = env_int("SYMONEURAL_STREAMER_VRAM_FLOOR", 1024, 0, 16000)


def ts_sync_offset(data: bytes, packets: int = 3) -> int:
    """Offset of the first MPEG-TS packet in `data`, or -1 if no lockstep 188B sync pattern."""
    span = 188 * (packets - 1)
    limit = min(188, len(data) - span)
    for off in range(max(0, limit)):
        if all(data[off + 188 * i] == 0x47 for i in range(packets)):
            return off
    return -1


def looks_like_error_page(ctype: str, head: bytes) -> bool:
    """True when what arrived is a document about the stream rather than a media stream."""
    lead = head.lstrip(b"\xef\xbb\xbf \r\n\t")[:64].lower()
    if lead.startswith(_MARKUP_LEADS):
        return True
    if head[4:8] in (b"ftyp", b"styp", b"moof", b"moov", b"sidx"):
        return False
    texty = ctype.startswith("text/") or ctype in _TEXTY_TYPES
    return bool(texty) and ts_sync_offset(head) < 0


def match_video_codec(line: str) -> str:
    """Allow-listed video codec token from one ffmpeg input dump line, or ''."""
    m = _VIDEO_RE.search(line or "")
    if not m:
        return ""
    token = m.group(1).lower()
    return token if token in VIDEO_CODECS else ""


def match_audio_codec(line: str) -> str:
    """Allow-listed audio codec token from one ffmpeg input dump line, or ''."""
    m = _AUDIO_RE.search(line or "")
    if not m:
        return ""
    token = m.group(1).lower()
    return token if token in AUDIO_CODECS else ""


@dataclass(frozen=True)
class RepairPlan:
    """How to make one session's codecs playable in browser MSE."""

    vargs: tuple[str, ...]
    aargs: tuple[str, ...]
    reason: str
    uses_gpu: bool


def plan_repair(vcodec: str, acodec: str, nvenc: bool = False) -> RepairPlan | None:
    """Return the minimal re-encode plan making `vcodec`/`acodec` MSE-playable, or None."""
    v_bad = bool(vcodec) and vcodec not in PLAYABLE_VIDEO
    a_bad = bool(acodec) and acodec not in PLAYABLE_AUDIO
    if not v_bad and not a_bad:
        return None
    aargs = ("-c:a", "aac", "-b:a", "128k") if a_bad else ("-c:a", "copy")
    if not v_bad:
        return RepairPlan(
            ("-c:v", "copy"),
            aargs,
            f"soundtrack re-encoded from {acodec} to aac",
            False,
        )
    if nvenc:
        vargs = ("-c:v", "h264_nvenc", "-preset", "p4", "-b:v", "6M")
        gpu = True
    else:
        vargs = ("-c:v", "libx264", "-preset", "veryfast", "-b:v", "6M")
        gpu = False
    reason = f"picture re-encoded from {vcodec} to h264"
    if a_bad:
        reason += f", soundtrack from {acodec} to aac"
    return RepairPlan(vargs, aargs, reason, gpu)


_NVENC: bool | None = None


def nvenc_available(ffmpeg_bin: str | None = None) -> bool:
    """Check once, lazily, whether `ffmpeg_bin` advertises `h264_nvenc`."""
    global _NVENC
    if _NVENC is None:
        exe = ffmpeg_bin or shutil.which("ffmpeg")
        if not exe:
            _NVENC = False
        else:
            try:
                out = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, timeout=10).stdout
                _NVENC = b"h264_nvenc" in out
            except Exception:
                _NVENC = False
    return _NVENC


def vram_free_mib() -> int | None:
    """Return free GPU memory in MiB via `nvidia-smi`, or None when unavailable."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None
    try:
        out = subprocess.run(
            [smi, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            timeout=5,
            text=True,
        ).stdout
        return int(out.strip().splitlines()[0].strip())
    except Exception:
        return None


def may_use_video_engine(repair_mode: str = "auto", ffmpeg_bin: str | None = None) -> bool:
    """True when NVENC is allowed, present, and free VRAM clears VRAM_FLOOR_MIB."""
    if repair_mode == "cpu" or not nvenc_available(ffmpeg_bin):
        return False
    free = vram_free_mib()
    return free is not None and free >= VRAM_FLOOR_MIB
