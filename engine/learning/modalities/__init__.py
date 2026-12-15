"""Multimodal I/O adapters (Device Telemetry, Voice STT/TTS, Vision) for LearnByInteraction."""

from .telemetry import collect_device_telemetry, format_telemetry_context
from .vision import VisionAdapter
from .voice import VoiceAdapter

__all__ = [
    "VisionAdapter",
    "VoiceAdapter",
    "collect_device_telemetry",
    "format_telemetry_context",
]
