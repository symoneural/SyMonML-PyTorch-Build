"""Zone-neutral runtime role and FHS-first model/binary path resolution.

Allows Symon_ThinClient, Symon_Server, and Symon_Engine to run cleanly on
standard Linux FHS layouts (/var/lib/symon/models, /usr/bin/symon-render) on
Yocto/dedicated nodes while remaining 100% backwards-compatible with existing
host developer paths when no FHS path or environment override is present.
"""
from __future__ import annotations

import os
from pathlib import Path

VALID_SYMON_ROLES = ("all", "thinclient", "server", "engine")

FHS_MODELS_DIR = Path("/var/lib/symon/models")
FHS_RENDER_BIN = Path("/usr/bin/symon-render")


def runtime_role() -> str:
    """Return the active Symon runtime role ('all', 'thinclient', 'server', or 'engine')."""
    raw = os.environ.get("SYMON_ROLE", "all").strip().lower()
    if raw in VALID_SYMON_ROLES:
        return raw
    return "all"


def models_dir() -> Path:
    """Resolve the model weights root (SYMON_MODELS_DIR -> /var/lib/symon/models -> host cache fallback)."""
    override = os.environ.get("SYMON_MODELS_DIR", "").strip()
    if override:
        return Path(override)
    if FHS_MODELS_DIR.is_dir():
        return FHS_MODELS_DIR
    return Path.home() / ".cache" / "symon-preview-models"


def sd_models_dir() -> Path:
    """Resolve the diffusion/image-render weights directory."""
    override = os.environ.get("SYMON_SD_MODELS_DIR", "").strip()
    if override:
        return Path(override)
    return models_dir() / "sd"


def default_llm_model() -> Path:
    """Resolve the default GGUF chat model path."""
    override = os.environ.get("SYMON_GGUF_MODEL", "").strip()
    if override:
        return Path(override)
    return models_dir() / "Symon-27B-IQ4_XS.gguf"


def default_mmproj_model() -> Path:
    """Resolve the default multimodal projector GGUF path."""
    override = (
        os.environ.get("SYMON_MMPROJ_GGUF", "").strip()
        or os.environ.get("SYMON_MMPROJ_MODEL", "").strip()
    )
    if override:
        return Path(override)
    return models_dir() / "mmproj-BF16.gguf"


def default_sd_checkpoint() -> Path:
    """Resolve the default Sigils/diffusion checkpoint path."""
    return sd_models_dir() / "SSD-1B-A1111.safetensors"


def default_sd_vae() -> Path:
    """Resolve the default Sigils/diffusion VAE path."""
    return sd_models_dir() / "sdxl.vae.safetensors"


def default_render_binary() -> Path:
    """Resolve the GPU image renderer binary (env override -> /usr/bin/symon-render -> host fallback)."""
    override = (
        os.environ.get("SYMON_SIGIL_ENGINE", "").strip()
        or os.environ.get("SYMON_RENDER_BIN", "").strip()
    )
    if override:
        return Path(override)
    if FHS_RENDER_BIN.is_file():
        return FHS_RENDER_BIN
    return (
        Path.home()
        / ".symon_serve"
        / "Symon_Links"
        / "engines"
        / "stable-diffusion.cpp-symon"
        / "build"
        / "bin"
        / "symon-render"
    )
