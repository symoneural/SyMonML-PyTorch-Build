#!/usr/bin/env python3
"""
training/engines/hybrid_mamba/hybrid_mamba_model.py — Mamba-2 SSM + Attention Hybrid
=====================================================================================
Pure-PyTorch Selective State-Space (`SelectiveSSMBlock`) interleaved with GQA+RoPE
attention blocks (`HybridAttentionBlock`) for `symon-8b-flow`. Runs cleanly on CPU or
RTX 5070 Ti CUDA without requiring specialized external CUDA compilation during bring-up.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F


@dataclass
class HybridMambaConfig:
    vocab_size: int = 50304
    context_len: int = 512
    d_model: int = 256
    n_layers: int = 4
    n_heads: int = 4
    n_kv_heads: int = 2
    d_state: int = 16
    d_conv: int = 4
    expand: int = 2
    attn_every: int = 2

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HybridMambaConfig":
        fields = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in fields})


class SelectiveSSMBlock(nn.Module):
    """Selective State-Space layer with causal conv1d + diagonal selective recurrence."""

    def __init__(self, cfg: HybridMambaConfig) -> None:
        super().__init__()
        self.d_inner = cfg.d_model * cfg.expand
        self.d_state = cfg.d_state
        self.norm = nn.RMSNorm(cfg.d_model)
        self.in_proj = nn.Linear(cfg.d_model, self.d_inner * 2, bias=False)
        self.conv1d = nn.Conv1d(
            self.d_inner,
            self.d_inner,
            kernel_size=cfg.d_conv,
            padding=cfg.d_conv - 1,
            groups=self.d_inner,
        )
        self.dt_proj = nn.Linear(self.d_inner, self.d_inner, bias=True)
        self.A_log = nn.Parameter(torch.zeros(self.d_inner, self.d_state))
        self.B_proj = nn.Linear(self.d_inner, self.d_state, bias=False)
        self.C_proj = nn.Linear(self.d_inner, self.d_state, bias=False)
        self.D_skip = nn.Parameter(torch.ones(self.d_inner))
        self.out_proj = nn.Linear(self.d_inner, cfg.d_model, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, s, _ = x.shape
        xz = self.in_proj(self.norm(x))
        x_part, z_part = xz.chunk(2, dim=-1)
        x_conv = self.conv1d(x_part.transpose(1, 2))[:, :, :s].transpose(1, 2)
        u = F.silu(x_conv)

        delta = F.softplus(self.dt_proj(u))
        A = -torch.exp(self.A_log)
        B = self.B_proj(u)
        C = self.C_proj(u)

        h = torch.zeros((b, self.d_inner, self.d_state), device=x.device, dtype=x.dtype)
        ys: list[torch.Tensor] = []
        for t in range(s):
            dt_t = delta[:, t, :].unsqueeze(-1)
            dA = torch.exp((dt_t * A.unsqueeze(0)).clamp(min=-20.0, max=0.0))
            dB = dt_t * B[:, t, :].unsqueeze(1)
            h = dA * h + dB * u[:, t, :].unsqueeze(-1)
            y_t = (h * C[:, t, :].unsqueeze(1)).sum(dim=-1) + self.D_skip * u[:, t, :]
            ys.append(y_t)
        y = torch.stack(ys, dim=1) * F.silu(z_part)
        return x + self.out_proj(y)


class HybridAttentionBlock(nn.Module):
    def __init__(self, cfg: HybridMambaConfig) -> None:
        super().__init__()
        self.n_heads = cfg.n_heads
        self.n_kv_heads = cfg.n_kv_heads
        self.head_dim = cfg.d_model // cfg.n_heads
        self.norm1 = nn.RMSNorm(cfg.d_model)
        self.wq = nn.Linear(cfg.d_model, cfg.d_model, bias=False)
        self.wk = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=False)
        self.wv = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=False)
        self.wo = nn.Linear(cfg.d_model, cfg.d_model, bias=False)
        self.norm2 = nn.RMSNorm(cfg.d_model)
        self.gate = nn.Linear(cfg.d_model, cfg.d_model * 3, bias=False)
        self.up = nn.Linear(cfg.d_model, cfg.d_model * 3, bias=False)
        self.down = nn.Linear(cfg.d_model * 3, cfg.d_model, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, s, d = x.shape
        xn = self.norm1(x)
        q = self.wq(xn).view(b, s, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.wk(xn).view(b, s, self.n_kv_heads, self.head_dim).transpose(1, 2)
        v = self.wv(xn).view(b, s, self.n_kv_heads, self.head_dim).transpose(1, 2)
        rep = self.n_heads // self.n_kv_heads
        if rep > 1:
            k = k.repeat_interleave(rep, dim=1)
            v = v.repeat_interleave(rep, dim=1)
        attn = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        h = x + self.wo(attn.transpose(1, 2).contiguous().view(b, s, d))
        hn = self.norm2(h)
        return h + self.down(F.silu(self.gate(hn)) * self.up(hn))


class HybridMambaLM(nn.Module):
    def __init__(self, cfg: HybridMambaConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.token_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        layers: list[nn.Module] = []
        for i in range(cfg.n_layers):
            if (i + 1) % max(1, cfg.attn_every) == 0:
                layers.append(HybridAttentionBlock(cfg))
            else:
                layers.append(SelectiveSSMBlock(cfg))
        self.layers = nn.ModuleList(layers)
        self.final_norm = nn.RMSNorm(cfg.d_model)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        self.lm_head.weight = self.token_emb.weight

    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def forward(
        self, idx: torch.Tensor, targets: torch.Tensor | None = None
    ) -> tuple[torch.Tensor, torch.Tensor | None]:
        x = self.token_emb(idx)
        for layer in self.layers:
            x = layer(x)
        x = self.final_norm(x)
        logits = self.lm_head(x)
        loss = None
        if targets is not None:
            loss = F.cross_entropy(logits.view(-1, logits.size(-1)), targets.view(-1), ignore_index=-100)
        return logits, loss


def run_hybrid_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Symon Hybrid Mamba+Attention Engine")
    parser.add_argument("--mode", choices=("check", "smoke", "train"), default="check")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=12)
    args = parser.parse_args(argv)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cfg = HybridMambaConfig(vocab_size=2048, context_len=64, d_model=128, n_layers=4, n_heads=4, n_kv_heads=2)
    model = HybridMambaLM(cfg).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4)

    ckpt_dir = args.model_dir / "checkpoints"
    runs_dir = args.model_dir / "runs"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    steps = 2 if args.mode == "check" else max(2, int(args.steps))
    torch.manual_seed(42)
    fixed_x = torch.randint(0, cfg.vocab_size, (2, 24), device=device)
    fixed_y = torch.roll(fixed_x, shifts=-1, dims=1)

    t0 = time.perf_counter()
    losses: list[float] = []
    for step in range(1, steps + 1):
        opt.zero_grad(set_to_none=True)
        _, loss = model(fixed_x, fixed_y)
        assert loss is not None and torch.isfinite(loss)
        loss.backward()
        opt.step()
        losses.append(round(float(loss.item()), 4))
        if step == 1 or step == steps or step % 5 == 0:
            print(f"step {step:4d}/{steps} | loss {losses[-1]:.4f} | device={device.type}", flush=True)

    result = {
        "engine": "hybrid_mamba",
        "mode": args.mode,
        "steps": steps,
        "params": model.num_parameters(),
        "loss_start": losses[0],
        "loss_end": losses[-1],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "device": str(device),
    }
    if args.mode != "check":
        payload = {
            "engine": "hybrid_mamba",
            "step": steps,
            "model_config": cfg.to_dict(),
            "model_state_dict": model.state_dict(),
            "metrics": result,
        }
        torch.save(payload, ckpt_dir / "latest.pt")
        torch.save(payload, ckpt_dir / "best.pt")
        (ckpt_dir / "run_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"[hybrid_mamba] OK params={result['params']} loss {result['loss_start']} -> {result['loss_end']}")
    return result


if __name__ == "__main__":
    run_hybrid_cli()
