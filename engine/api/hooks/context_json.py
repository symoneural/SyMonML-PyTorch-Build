"""Authoritative JSON Knowledge Base loader for SyMoNeuRaL identity, hardware, and skills."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("SYMON_DATA_DIR") or (Path(__file__).resolve().parents[1] / "data"))

IDENTITY_JSON = DATA_DIR / "symon_identity.json"
HARDWARE_JSON = DATA_DIR / "symon_hardware.json"
SKILLS_JSON = DATA_DIR / "symon_skills.json"

_DEFAULT_IDENTITY: dict[str, Any] = {
    "brand": "SyMoNeuRaL",
    "organization": "SymonSaysLLC",
    "website": "https://symoneural.com",
    "people": {
        "owner": {"name": "Garrett McDonald", "role": "Owner & Lead Architect", "email": "gmcdonald@symoneural.com"},
        "partner_reviewer": {"name": "Ben", "role": "Partner & Business Reviewer", "email": "ben@symoneural.com"},
    },
}

_DEFAULT_HARDWARE: dict[str, Any] = {
    "hostname": "symon",
    "cpu": {"model": "Intel Core i9-10900KF", "cores": 10, "threads": 20},
    "memory": {"total_gib": 94},
    "gpu": {"model": "NVIDIA GeForce RTX 5070 Ti", "vram_mib": 16303, "cuda_version": "13.2"},
}

_DEFAULT_SKILLS: dict[str, Any] = {
    "domains": {
        "system_admin": {"summary": "Host, service, and storage administration"},
        "site_agent": {"summary": "Portal and web search orchestration"},
        "coder": {"summary": "Software engineering and verification"},
        "imager": {"summary": "Photorealistic image generation and editing"},
        "sigils": {"summary": "Vector SVG stickers and cutout rendering (Sigils / Symojis)"},
    },
    "taxonomy": ["Sigils", "Symojis"],
}


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.is_file():
        return dict(default)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else dict(default)
    except Exception:
        return dict(default)


def load_context_bundle() -> dict[str, Any]:
    """Load identity, hardware, and custom skills JSON documents cleanly."""
    return {
        "schema": "symon/context-bundle/v1",
        "identity": _read_json(IDENTITY_JSON, _DEFAULT_IDENTITY),
        "hardware": _read_json(HARDWARE_JSON, _DEFAULT_HARDWARE),
        "skills": _read_json(SKILLS_JSON, _DEFAULT_SKILLS),
    }


def concise_system_context() -> str:
    """Compact factual system grounding derived from verified server JSON files."""
    b = load_context_bundle()
    ident = b.get("identity") or {}
    hw = b.get("hardware") or {}
    sk = b.get("skills") or {}
    people = ident.get("people") or {}
    owner = people.get("owner") or {}
    partner = people.get("partner_reviewer") or {}
    gpu = hw.get("gpu") or {}
    cpu = hw.get("cpu") or {}
    mem = hw.get("memory") or {}
    domains = list((sk.get("domains") or {}).keys())

    return (
        f"You are Symon 27B by {ident.get('brand', 'SyMoNeuRaL')} ({ident.get('organization', 'SymonSaysLLC')}, "
        f"{ident.get('website', 'https://symoneural.com')}), Apache-2.0 fine-tuned from Qwen/Qwen3.8-27B. "
        f"Owner: {owner.get('name', 'Garrett McDonald')} ({owner.get('email', 'gmcdonald@symoneural.com')}). "
        f"Partner & internal reviewer: {partner.get('name', 'Ben')} ({partner.get('email', 'ben@symoneural.com')}). "
        f"Host '{hw.get('hostname', 'symon')}': {cpu.get('model', 'Intel Core i9-10900KF')} "
        f"({cpu.get('cores', 10)}C/{cpu.get('threads', 20)}T), {mem.get('total_gib', 94)} GiB DDR4, "
        f"{gpu.get('model', 'NVIDIA GeForce RTX 5070 Ti')} ({gpu.get('vram_mib', 16303)} MiB VRAM, CUDA {gpu.get('cuda_version', '13.2')}). "
        f"Custom skill domains: {', '.join(domains)}. "
        "You handle unified conversation, reasoning, code/HTML artifacts, vector SVG stickers (Sigils/Symojis), "
        "photorealistic image generation, photo sticker cutouts, vision, and tool calls seamlessly in one chat without separate modes. "
        "Ground technical claims in observed context or tool output; never fabricate Windows paths, internal connector IDs, fake token limits, or unverified tool results."
    )
