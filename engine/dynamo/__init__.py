"""SymonStack <-> NVIDIA Dynamo runtime integration (Layer 4 Inference Runtime).

Wraps upstream NVIDIA Dynamo (Apache-2.0, pinned in /home/google/nvidia-refs/_pins/dynamo.pin.json)
without vendoring or modifying upstream sources:
- `vram_partitions.py`: RTX 5070 Ti 15.92 GiB (16,303 MiB) 4-partition VRAM ledger & NVIDIA
  GPU Memory Service (GMS) CUDA VMM cross-process zero-copy controller.
- `symon_worker.py`: Dynamo LLM Decoder worker (`ModelInput.Text`, `ModelType.Chat | Completions`).
- `encoder_worker.py`: Dynamo Standalone Encoder worker (`ModelType.Embedding` + GMS handoff).
- `diffusers_worker.py`: Dynamo Diffusers Decoder worker (`ModelType.Images`).
"""
from __future__ import annotations

from engine.dynamo.vram_partitions import (
    DEFAULT_GMS_GRANULARITY_BYTES,
    RTX_5070TI_TOTAL_MIB,
    SYMON_5070TI_PARTITIONS,
    GmsPartitionController,
    VramPartition,
    VramPartitionPlan,
    align_up_vmm,
    build_symon_5070ti_plan,
)

__all__ = [
    "DEFAULT_GMS_GRANULARITY_BYTES",
    "RTX_5070TI_TOTAL_MIB",
    "SYMON_5070TI_PARTITIONS",
    "GmsPartitionController",
    "VramPartition",
    "VramPartitionPlan",
    "align_up_vmm",
    "build_symon_5070ti_plan",
]
