"""Canonical PyTorch Transformer 322M/track architecture & training primitives."""

from .config_322m import ModelConfig
from .transformer_322m import ModernTransformerLM

__all__ = ["ModelConfig", "ModernTransformerLM"]
