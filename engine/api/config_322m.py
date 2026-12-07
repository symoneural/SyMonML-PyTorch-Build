"""Standalone ModelConfig for engine/api (no cross-folder imports)."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class ModelConfig:
    vocab_size: int = 50_304
    context_len: int = 1024
    d_model: int = 1024
    n_layers: int = 24
    n_heads: int = 16
    n_kv_heads: int = 4
    d_ff: int = 2816
    rope_theta: float = 10_000.0
    dropout: float = 0.0
    use_qk_norm: bool = True
    use_grad_checkpoint: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ModelConfig":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)
