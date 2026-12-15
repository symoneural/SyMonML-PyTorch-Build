# `engine/learning/` — Interactive Learning, Capacity Adaptation & Multimodal Sensors

Permanent functional layer under `engine/` for human-in-the-loop continual teaching,
hardware capacity monitoring, and local sensor adapters (`VisionAdapter`, `VoiceAdapter`, telemetry):

- [`live_teach.py`](live_teach.py): Interactive BF16 gradient refinement loop with assistant-only loss masking and DPO pair capture.
- [`capacity_monitor.py`](capacity_monitor.py): Private sysadmin hardware VRAM/saturation advisor writing JSONL alerts to `training/symon-322m-instruct/align/admin_alerts/`.
- [`modalities/`](modalities/README.md): Local vision, voice STT/TTS, and GPU/host telemetry sensors decoupled from neural model definitions (`engine/training/`).
