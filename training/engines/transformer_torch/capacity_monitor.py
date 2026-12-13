"""
training/engines/transformer_torch/capacity_monitor.py — Private Sysadmin Hardware & Capacity Advisor
====================================================================================================
Monitors live GPU VRAM pressure, accumulated human-interaction volume, and anchor
retention drift during interactive learning — writing structured upgrade advisories
ONLY to the private sysadmin log (`training/symon-322m-instruct/align/admin_alerts/hardware_advisory.jsonl`),
never interrupting or cluttering the end-user conversation!

Why this architecture works in the real world:
  1. Start on a compact edge/single-GPU model (e.g., 322M -> 1.7B -> 4B).
  2. Continuously learn from user interactions & archive every verified pair in
     `training/symon-322m-instruct/align/sessions/interactions.jsonl`.
  3. When VRAM utilization crosses threshold (>88%), or interaction volume / anchor
     drift signals that the current parameter tier is saturated, emit a structured
     JSON advisory to the sysadmin recommending the exact next capacity tier
     (e.g., LoRA rank expansion -> larger base model distillation -> 24-48 GB GPU).
"""

from __future__ import annotations

import json
import socket
from datetime import datetime, timezone
from pathlib import Path

import torch


class SysadminCapacityMonitor:
    """Silently evaluates hardware headroom & model capacity saturation for sysadmins."""

    def __init__(
        self,
        advisory_path: Path = Path(__file__).resolve().parents[2] / "symon-322m-instruct/align/admin_alerts/hardware_advisory.jsonl",
        vram_warn_ratio: float = 0.88,
        saturation_updates_threshold: int = 500,
    ) -> None:
        self.advisory_path = advisory_path
        self.vram_warn_ratio = vram_warn_ratio
        self.saturation_updates_threshold = saturation_updates_threshold
        self._last_alert_step = -1

    def check_and_record(
        self,
        *,
        total_updates: int,
        model_params: int,
        last_loss_before: float,
        last_loss_after: float,
        device: torch.device,
    ) -> dict | None:
        """
        Inspect live hardware & learning signals. Returns an advisory dict ONLY when
        a hardware or model-capacity threshold is triggered (and logs it privately
        to `advisory_path` without printing anything to the end user).
        """
        reasons: list[str] = []
        recommendations: list[str] = []
        vram_info: dict = {}

        if device.type == "cuda" and torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            total_gb = props.total_memory / (1024**3)
            peak_gb = torch.cuda.max_memory_reserved() / (1024**3)
            ratio = peak_gb / max(total_gb, 1e-6)
            vram_info = {
                "gpu_name": props.name,
                "total_vram_gb": round(total_gb, 2),
                "peak_reserved_gb": round(peak_gb, 2),
                "utilization_ratio": round(ratio, 3),
            }
            if ratio >= self.vram_warn_ratio:
                reasons.append(f"vram_pressure_high ({peak_gb:.2f}/{total_gb:.2f} GB = {ratio*100:.1f}%)")
                recommendations.append(
                    "Enable LoRA-only live updates (drops VRAM to ~5 GB) or provision a >=24 GB VRAM GPU node."
                )

        if total_updates > 0 and total_updates % self.saturation_updates_threshold == 0 and total_updates != self._last_alert_step:
            reasons.append(f"interaction_milestone_reached ({total_updates} live updates on {model_params/1e6:.1f}M params)")
            recommendations.append(
                "Run consolidated replay SFT/DPO from training/symon-322m-instruct/align/sessions/interactions.jsonl; "
                "if anchor retention loss drifts > +0.15, promote to next parameter tier (e.g. 1.7B-4B on >=24 GB GPU)."
            )

        if not reasons:
            return None

        self._last_alert_step = total_updates
        advisory = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "hostname": socket.gethostname(),
            "audience": "sysadmin_only",
            "severity": "action_recommended",
            "total_updates": total_updates,
            "model_params": model_params,
            "last_update_loss": {"before": round(last_loss_before, 4), "after": round(last_loss_after, 4)},
            "hardware": vram_info,
            "triggers": reasons,
            "recommendations": recommendations,
        }
        self.advisory_path.parent.mkdir(parents=True, exist_ok=True)
        with self.advisory_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(advisory) + "\n")
        return advisory
