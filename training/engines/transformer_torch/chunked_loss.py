#!/usr/bin/env python3
"""
training/engines/transformer_torch/chunked_loss.py — VRAM-Safe Chunked LM Loss Helpers
=====================================================================================
Shared between SFT (`train_sft.py`) and DPO (`train_dpo.py`) so full 4,096-context
sequences never materialize the full (B, T, vocab_size) logits tensor in VRAM.
"""

from __future__ import annotations

import torch
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint


def forward_hidden(model, idx: torch.Tensor) -> torch.Tensor:
    """Run ModernTransformerLM backbone up to final RMSNorm without materializing logits."""
    B, T = idx.shape
    if T > model.cfg.context_len:
        raise ValueError(f"Sequence length {T} exceeds context_len {model.cfg.context_len}")

    cos = model.rope_cos[:, :, :T, :]
    sin = model.rope_sin[:, :, :T, :]
    x = model.token_emb(idx)

    for block in model.blocks:
        if model.cfg.use_grad_checkpoint and model.training and torch.is_grad_enabled():
            x, _ = checkpoint(block, x, cos, sin, None, False, use_reentrant=False)
        else:
            x, _ = block(x, cos, sin, kv_cache=None, use_cache=False)

    return model.final_norm(x)


def chunked_masked_ce(
    model,
    h: torch.Tensor,
    targets: torch.Tensor,
    chunk_size: int = 1024,
) -> torch.Tensor:
    """Compute exact ignore_index=-100 cross-entropy across token chunks."""
    h_flat = h.reshape(-1, h.size(-1))
    t_flat = targets.reshape(-1)
    n_tokens = t_flat.numel()
    valid_count = (t_flat != -100).sum().clamp(min=1)
    total_loss = h.new_zeros((), dtype=torch.float32)

    def _ce_slice(hc: torch.Tensor, tc: torch.Tensor) -> torch.Tensor:
        return F.cross_entropy(model.lm_head(hc), tc, ignore_index=-100, reduction="sum").float()

    use_ckpt = bool(model.training and torch.is_grad_enabled() and h.requires_grad)
    for start in range(0, n_tokens, chunk_size):
        hc = h_flat[start : start + chunk_size]
        tc = t_flat[start : start + chunk_size]
        if use_ckpt:
            total_loss = total_loss + checkpoint(_ce_slice, hc, tc, use_reentrant=False)
        else:
            total_loss = total_loss + _ce_slice(hc, tc)

    return total_loss / valid_count.to(torch.float32)


def chunked_seq_logps(
    model,
    idx: torch.Tensor,
    targets: torch.Tensor,
    chunk_size: int = 1024,
) -> torch.Tensor:
    """Compute exact per-sequence response log-prob sum over non-masked tokens in VRAM-safe slices."""
    h = forward_hidden(model, idx)
    B, T, _ = h.shape
    seq_step = max(1, chunk_size // max(1, B))
    total_nll = h.new_zeros((B,), dtype=torch.float32)

    def _nll_slice(hs: torch.Tensor, ts: torch.Tensor) -> torch.Tensor:
        logits = model.lm_head(hs)
        nll = F.cross_entropy(
            logits.reshape(-1, logits.size(-1)),
            ts.reshape(-1),
            ignore_index=-100,
            reduction="none",
        ).view(ts.size(0), ts.size(1))
        mask = (ts != -100).to(torch.float32)
        return (nll.float() * mask).sum(dim=-1)

    use_ckpt = bool(model.training and torch.is_grad_enabled() and h.requires_grad)
    for t0 in range(0, T, seq_step):
        hs = h[:, t0 : t0 + seq_step, :]
        ts = targets[:, t0 : t0 + seq_step]
        if use_ckpt:
            total_nll = total_nll + checkpoint(_nll_slice, hs, ts, use_reentrant=False)
        else:
            total_nll = total_nll + _nll_slice(hs, ts)

    return -total_nll
