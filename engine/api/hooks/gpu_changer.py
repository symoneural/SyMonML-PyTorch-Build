"""Multi-Disc GPU Model Scheduler ("DVD Changer") for single-GPU 16 GB RTX 5070 Ti."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass
class DiscSlot:
    disc_id: str
    label: str
    kind: str  # llm | diffusion | training | cpu_only
    est_vram_mib: int
    installed: bool = False
    device: str = "gpu"
    detail: str = ""
    warm_in_ram: bool = False


class GpuDiscChanger:
    """Thread-safe exclusive GPU carousel scheduler with warm host RAM awareness.

    Since a single 16 GB GPU cannot simultaneously hold a 13.8 GB 27B LLM and a raster
    diffusion model, this changer ejects the current GPU disc (keeping weight pages
    warm in Linux's 94 GiB page cache), drains in-flight requests, and loads the requested
    disc on demand. CPU-only operations (photo sticker cutouts via ffmpeg/chroma) never
    trigger a disc swap.
    """

    def __init__(self, vram_budget_mib: int = 15920) -> None:
        self._lock = threading.RLock()
        self.vram_budget_mib = vram_budget_mib
        self.active_disc_id: str | None = "symon-27b"
        self.swapping: bool = False
        self.last_swap_sec: float | None = None
        self.swap_count: int = 0
        self.slots: dict[str, DiscSlot] = {
            "symon-27b": DiscSlot(
                disc_id="symon-27b",
                label="Symon 27B",
                kind="llm",
                est_vram_mib=14084,
                installed=True,
                device="gpu",
                detail="Chat, Code, SVG Sigils, Vision & Tools",
                warm_in_ram=True,
            ),
            "sigils-cutout": DiscSlot(
                disc_id="sigils-cutout",
                label="Sticker Cutout",
                kind="cpu_only",
                est_vram_mib=0,
                installed=True,
                device="cpu",
                detail="Transparent PNG cutout from uploaded images (no GPU swap)",
                warm_in_ram=True,
            ),
            "symon-imager": DiscSlot(
                disc_id="symon-imager",
                label="Symon Imager",
                kind="diffusion",
                est_vram_mib=5120,
                installed=Path("/home/google/.cache/symon-preview-models/sd/SSD-1B-A1111.safetensors").is_file(),
                device="gpu",
                detail="SSD-1B-A1111 + sdxl.vae (Apache-2.0 / MIT CUDA raster diffusion)",
                warm_in_ram=False,
            ),
        }

    def register_disc(self, slot: DiscSlot) -> None:
        with self._lock:
            self.slots[slot.disc_id] = slot

    def acquire_disc(
        self,
        disc_id: str,
        *,
        drain_fn: Callable[[], None] | None = None,
        eject_fn: Callable[[str], None] | None = None,
        load_fn: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            slot = self.slots.get(disc_id)
            if slot is None:
                raise KeyError(f"Unknown GPU disc slot: {disc_id}")
            if not slot.installed:
                raise RuntimeError(f"Disc '{disc_id}' is not installed yet")

            # CPU-only discs (e.g. photo cutout matte) run concurrently without ejecting GPU
            if slot.device == "cpu" or slot.est_vram_mib == 0:
                return {
                    "ok": True,
                    "active_disc": self.active_disc_id,
                    "requested_disc": disc_id,
                    "swapped": False,
                    "device": "cpu",
                }

            if self.active_disc_id == disc_id:
                return {
                    "ok": True,
                    "active_disc": self.active_disc_id,
                    "requested_disc": disc_id,
                    "swapped": False,
                    "device": "gpu",
                }

            t0 = time.perf_counter()
            self.swapping = True
            prev = self.active_disc_id
            try:
                if drain_fn is not None:
                    drain_fn()
                if prev and eject_fn is not None:
                    eject_fn(prev)
                    if prev in self.slots:
                        self.slots[prev].warm_in_ram = True
                if load_fn is not None:
                    load_fn(disc_id)
                self.active_disc_id = disc_id
                self.swap_count += 1
                self.last_swap_sec = round(time.perf_counter() - t0, 3)
                return {
                    "ok": True,
                    "active_disc": self.active_disc_id,
                    "previous_disc": prev,
                    "swapped": True,
                    "swap_sec": self.last_swap_sec,
                    "device": "gpu",
                }
            finally:
                self.swapping = False

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "schema": "gpu-changer/v1",
                "vram_budget_mib": self.vram_budget_mib,
                "active_disc": self.active_disc_id,
                "swapping": self.swapping,
                "swap_count": self.swap_count,
                "last_swap_sec": self.last_swap_sec,
                "discs": [
                    {
                        "disc_id": s.disc_id,
                        "label": s.label,
                        "kind": s.kind,
                        "est_vram_mib": s.est_vram_mib,
                        "installed": s.installed,
                        "device": s.device,
                        "warm_in_ram": s.warm_in_ram,
                        "active": self.active_disc_id == s.disc_id,
                        "detail": s.detail,
                    }
                    for s in self.slots.values()
                ],
            }
