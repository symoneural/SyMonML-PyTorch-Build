"""Standalone ModernTransformerLM (RoPE + GQA + QK-Norm + SwiGLU) for engine/api."""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

_API_DIR = str(Path(__file__).resolve().parent)
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

from config_322m import ModelConfig


def precompute_rope_freqs(
    head_dim: int, max_seq_len: int, theta: float = 10_000.0
) -> tuple[torch.Tensor, torch.Tensor]:
    half_dim = head_dim // 2
    inv_freq = 1.0 / (theta ** (torch.arange(0, half_dim, dtype=torch.float32) / half_dim))
    positions = torch.arange(max_seq_len, dtype=torch.float32)
    angles = torch.outer(positions, inv_freq)
    return angles.cos()[None, None, :, :], angles.sin()[None, None, :, :]


def apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    x1, x2 = x.float().chunk(2, dim=-1)
    rotated = torch.cat([x1 * cos - x2 * sin, x2 * cos + x1 * sin], dim=-1)
    return rotated.to(x.dtype)


class GroupedQueryAttention(nn.Module):
    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.n_heads = cfg.n_heads
        self.n_kv_heads = cfg.n_kv_heads
        self.head_dim = cfg.d_model // cfg.n_heads
        self.dropout = cfg.dropout
        self.use_qk_norm = cfg.use_qk_norm

        self.wq = nn.Linear(cfg.d_model, cfg.n_heads * self.head_dim, bias=False)
        self.wk = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=False)
        self.wv = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=False)
        self.wo = nn.Linear(cfg.n_heads * self.head_dim, cfg.d_model, bias=False)
        self.wo._is_residual_proj = True

        if self.use_qk_norm:
            self.q_norm = nn.RMSNorm(self.head_dim)
            self.k_norm = nn.RMSNorm(self.head_dim)

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        kv_cache: tuple[torch.Tensor, torch.Tensor] | None = None,
        use_cache: bool = False,
    ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor] | None]:
        B, T, C = x.shape
        q = self.wq(x).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.wk(x).view(B, T, self.n_kv_heads, self.head_dim).transpose(1, 2)
        v = self.wv(x).view(B, T, self.n_kv_heads, self.head_dim).transpose(1, 2)

        if self.use_qk_norm:
            q = self.q_norm(q)
            k = self.k_norm(k)

        q = apply_rope(q, cos, sin)
        k = apply_rope(k, cos, sin)

        if kv_cache is not None:
            past_k, past_v = kv_cache
            k = torch.cat([past_k, k], dim=2)
            v = torch.cat([past_v, v], dim=2)
            is_causal = T > 1
        else:
            is_causal = True
        new_kv = (k, v) if use_cache else None

        y = F.scaled_dot_product_attention(
            q, k, v,
            dropout_p=self.dropout if self.training else 0.0,
            is_causal=is_causal,
            enable_gqa=(self.n_kv_heads != self.n_heads),
        )
        y = y.transpose(1, 2).contiguous().view(B, T, C)
        return self.wo(y), new_kv


class SwiGLUMLP(nn.Module):
    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.gate_proj = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.up_proj = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.down_proj = nn.Linear(cfg.d_ff, cfg.d_model, bias=False)
        self.down_proj._is_residual_proj = True

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.down_proj(F.silu(self.gate_proj(x)) * self.up_proj(x))


class ModernTransformerBlock(nn.Module):
    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.norm1 = nn.RMSNorm(cfg.d_model)
        self.attn = GroupedQueryAttention(cfg)
        self.norm2 = nn.RMSNorm(cfg.d_model)
        self.mlp = SwiGLUMLP(cfg)

    def forward(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        kv_cache: tuple[torch.Tensor, torch.Tensor] | None = None,
        use_cache: bool = False,
    ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor] | None]:
        attn_out, new_kv = self.attn(self.norm1(x), cos, sin, kv_cache=kv_cache, use_cache=use_cache)
        x = x + attn_out
        x = x + self.mlp(self.norm2(x))
        return x, new_kv


class ModernTransformerLM(nn.Module):
    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.token_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.blocks = nn.ModuleList([ModernTransformerBlock(cfg) for _ in range(cfg.n_layers)])
        self.final_norm = nn.RMSNorm(cfg.d_model)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        self.lm_head.weight = self.token_emb.weight

        head_dim = cfg.d_model // cfg.n_heads
        cos, sin = precompute_rope_freqs(head_dim, cfg.context_len, cfg.rope_theta)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)
        self._init_all_weights()

    def _init_all_weights(self) -> None:
        resid_std = 0.02 / math.sqrt(2 * self.cfg.n_layers)
        for module in self.modules():
            if isinstance(module, nn.Linear):
                std = resid_std if getattr(module, "_is_residual_proj", False) else 0.02
                nn.init.normal_(module.weight, mean=0.0, std=std)
            elif isinstance(module, nn.Embedding):
                nn.init.normal_(module.weight, mean=0.0, std=0.02)

    def _chunked_ce_loss(self, h: torch.Tensor, targets: torch.Tensor, chunk_size: int) -> torch.Tensor:
        h_flat = h.reshape(-1, h.size(-1))
        t_flat = targets.reshape(-1)
        n_tokens = t_flat.numel()
        total_loss = h.new_zeros((), dtype=torch.float32)

        def ce_slice(hc: torch.Tensor, tc: torch.Tensor) -> torch.Tensor:
            return F.cross_entropy(self.lm_head(hc), tc, reduction="sum")

        for start in range(0, n_tokens, chunk_size):
            hc = h_flat[start : start + chunk_size]
            tc = t_flat[start : start + chunk_size]
            if self.training:
                total_loss = total_loss + checkpoint(ce_slice, hc, tc, use_reentrant=False)
            else:
                total_loss = total_loss + ce_slice(hc, tc)
        return total_loss / n_tokens

    def forward(
        self,
        idx: torch.Tensor,
        targets: torch.Tensor | None = None,
        ce_chunk_size: int = 256,
        kv_caches: list[tuple[torch.Tensor, torch.Tensor]] | None = None,
        start_pos: int = 0,
    ):
        B, T = idx.shape
        cos = self.rope_cos[:, :, start_pos : start_pos + T, :]
        sin = self.rope_sin[:, :, start_pos : start_pos + T, :]
        x = self.token_emb(idx)
        new_caches = [] if kv_caches is not None else None

        for i, block in enumerate(self.blocks):
            if self.cfg.use_grad_checkpoint and self.training and kv_caches is None:
                x, _ = checkpoint(block, x, cos, sin, None, False, use_reentrant=False)
            else:
                use_cache = kv_caches is not None
                active_block = getattr(block, "_orig_mod", block) if (not self.training and use_cache) else block
                layer_cache = kv_caches[i] if use_cache else None
                x, new_kv = active_block(x, cos, sin, kv_cache=layer_cache, use_cache=use_cache)
                if new_caches is not None and new_kv is not None:
                    new_caches.append(new_kv)

        h = self.final_norm(x)
        if targets is not None:
            return None, self._chunked_ce_loss(h, targets, chunk_size=ce_chunk_size), None
        return self.lm_head(h), None, new_caches

    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def clean_state_dict(self) -> dict[str, torch.Tensor]:
        return {k.replace("._orig_mod.", "."): v for k, v in self.state_dict().items()}
