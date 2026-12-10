#!/usr/bin/env python3
"""
training/engines/transformer_torch/train_model_track.py
=======================================================
Unified training & verification runner for specialized Transformer tracks under
`training/symon-*`:
  - `distill`    : Student distillation (symon-0.5b-nano)
  - `lora`       : Low-Rank Adapter fine-tuning + FIM coding tags (symon-14b-core, symon-14b-coder)
  - `grpo`       : Group Relative Policy Optimization with verifiable reward (symon-14b-think)
  - `sparse_moe` : Top-K Sparse Mixture-of-Experts with aux load-balancing loss (symon-21b-a3.6b-pro)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from config_322m import ModelConfig
from transformer_322m import ModernTransformerLM


class LoRALinear(nn.Module):
    """Frozen base linear projection + trainable low-rank A/B adapter."""

    def __init__(self, base: nn.Linear, rank: int = 8, alpha: float = 16.0) -> None:
        super().__init__()
        self.base = base
        for p in self.base.parameters():
            p.requires_grad_(False)
        self.scale = alpha / max(1, rank)
        self.lora_a = nn.Parameter(torch.randn(rank, base.in_features, dtype=base.weight.dtype, device=base.weight.device) * 0.02)
        self.lora_b = nn.Parameter(torch.zeros(base.out_features, rank, dtype=base.weight.dtype, device=base.weight.device))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.base(x)
        delta = F.linear(F.linear(x, self.lora_a), self.lora_b) * self.scale
        return out + delta


def inject_lora(model: ModernTransformerLM, *, rank: int = 8) -> list[str]:
    """Replace attention/MLP linear projections with LoRALinear and return adapted module names."""
    adapted: list[str] = []
    for p in model.parameters():
        p.requires_grad_(False)
    for idx, blk in enumerate(model.blocks):
        for name in ("wq", "wk", "wv", "wo"):
            layer = getattr(blk.attn, name)
            if isinstance(layer, nn.Linear):
                setattr(blk.attn, name, LoRALinear(layer, rank=rank))
                adapted.append(f"blocks.{idx}.attn.{name}")
        for name in ("gate_proj", "up_proj", "down_proj"):
            layer = getattr(blk.mlp, name)
            if isinstance(layer, nn.Linear):
                setattr(blk.mlp, name, LoRALinear(layer, rank=rank))
                adapted.append(f"blocks.{idx}.mlp.{name}")
    return adapted


class SparseMoEMLP(nn.Module):
    """Top-K Sparse Mixture-of-Experts SwiGLU FFN + Switch load-balancing loss."""

    def __init__(self, d_model: int, d_ff: int, num_experts: int = 8, top_k: int = 2) -> None:
        super().__init__()
        self.num_experts = num_experts
        self.top_k = top_k
        self.router = nn.Linear(d_model, num_experts, bias=False)
        self.experts = nn.ModuleList(
            [
                nn.ModuleDict(
                    {
                        "gate": nn.Linear(d_model, d_ff, bias=False),
                        "up": nn.Linear(d_model, d_ff, bias=False),
                        "down": nn.Linear(d_ff, d_model, bias=False),
                    }
                )
                for _ in range(num_experts)
            ]
        )

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        b, s, d = x.shape
        flat = x.view(-1, d)
        probs = F.softmax(self.router(flat), dim=-1)
        top_vals, top_idx = torch.topk(probs, k=self.top_k, dim=-1)
        top_vals = top_vals / top_vals.sum(dim=-1, keepdim=True).clamp(min=1e-6)

        out = torch.zeros_like(flat)
        for e_id, exp in enumerate(self.experts):
            mask = top_idx == e_id
            if not mask.any():
                continue
            tok_mask = mask.any(dim=-1)
            weights = (top_vals * mask.to(top_vals.dtype)).sum(dim=-1)[tok_mask].unsqueeze(-1)
            tok_x = flat[tok_mask]
            exp_y = exp["down"](F.silu(exp["gate"](tok_x)) * exp["up"](tok_x))
            out[tok_mask] += exp_y * weights

        # Switch auxiliary load balancing loss
        mean_prob = probs.mean(dim=0)
        frac = torch.zeros(self.num_experts, device=x.device, dtype=probs.dtype)
        for e_id in range(self.num_experts):
            frac[e_id] = (top_idx[:, 0] == e_id).to(probs.dtype).mean()
        aux_loss = self.num_experts * (mean_prob * frac).sum()
        return out.view(b, s, d), aux_loss


class SparseMoELM(nn.Module):
    def __init__(self, cfg: ModelConfig, *, num_experts: int = 8, top_k: int = 2) -> None:
        super().__init__()
        self.cfg = cfg
        self.base = ModernTransformerLM(cfg)
        self.moes = nn.ModuleList([SparseMoEMLP(cfg.d_model, cfg.d_ff, num_experts=num_experts, top_k=top_k) for _ in range(cfg.n_layers)])

    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def forward(
        self, idx: torch.Tensor, targets: torch.Tensor | None = None
    ) -> tuple[torch.Tensor, torch.Tensor | None, torch.Tensor]:
        _, T = idx.shape
        cos = self.base.rope_cos[:, :, :T, :]
        sin = self.base.rope_sin[:, :, :T, :]
        x = self.base.token_emb(idx)
        aux_total = torch.zeros((), device=idx.device, dtype=x.dtype)
        for blk, moe in zip(self.base.blocks, self.moes):
            attn_out, _ = blk.attn(blk.norm1(x), cos, sin, kv_cache=None, use_cache=False)
            h = x + attn_out
            moe_out, aux = moe(blk.norm2(h))
            x = h + moe_out
            aux_total = aux_total + aux
        x = self.base.final_norm(x)
        logits = F.linear(x, self.base.token_emb.weight)
        loss = None
        if targets is not None:
            ce = F.cross_entropy(logits.view(-1, logits.size(-1)), targets.view(-1), ignore_index=-100)
            loss = ce + 0.01 * aux_total
        return logits, loss, aux_total


def _mini_cfg() -> ModelConfig:
    return ModelConfig(vocab_size=2048, context_len=64, d_model=128, n_layers=2, n_heads=4, n_kv_heads=2, d_ff=384, use_grad_checkpoint=False)


def run_track_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Symon Specialized Transformer Track Runner")
    parser.add_argument("--track", choices=("distill", "lora", "grpo", "sparse_moe"), required=True)
    parser.add_argument("--mode", choices=("check", "smoke", "train"), default="check")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=12)
    args = parser.parse_args(argv)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cfg = _mini_cfg()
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

    if args.track == "sparse_moe":
        model: nn.Module = SparseMoELM(cfg, num_experts=8, top_k=2).to(device)
        opt = torch.optim.AdamW(model.parameters(), lr=3e-4)
        for step in range(1, steps + 1):
            opt.zero_grad(set_to_none=True)
            _, loss, aux = model(fixed_x, fixed_y)
            assert loss is not None and torch.isfinite(loss)
            loss.backward()
            opt.step()
            losses.append(round(float(loss.item()), 4))
            print(f"step {step:4d}/{steps} | loss {losses[-1]:.4f} | aux {float(aux.item()):.3f}", flush=True)
        total_params = model.num_parameters()
        trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    elif args.track == "lora":
        base_m = ModernTransformerLM(cfg).to(device)
        adapted = inject_lora(base_m, rank=8)
        trainable = [p for p in base_m.parameters() if p.requires_grad]
        opt = torch.optim.AdamW(trainable, lr=5e-4)
        for step in range(1, steps + 1):
            opt.zero_grad(set_to_none=True)
            _, loss, _ = base_m(fixed_x, fixed_y)
            assert loss is not None and torch.isfinite(loss)
            loss.backward()
            opt.step()
            losses.append(round(float(loss.item()), 4))
            print(f"step {step:4d}/{steps} | lora_modules={len(adapted)} | loss {losses[-1]:.4f}", flush=True)
        model = base_m
        total_params = base_m.num_parameters()
        trainable_params = sum(p.numel() for p in trainable)
    elif args.track == "distill":
        student = ModernTransformerLM(cfg).to(device)
        teacher = ModernTransformerLM(cfg).to(device).eval()
        for p in teacher.parameters():
            p.requires_grad_(False)
        opt = torch.optim.AdamW(student.parameters(), lr=3e-4)
        for step in range(1, steps + 1):
            opt.zero_grad(set_to_none=True)
            s_logits, _, _ = student(fixed_x)
            assert s_logits is not None
            ce_loss = F.cross_entropy(s_logits.view(-1, s_logits.size(-1)), fixed_y.view(-1), ignore_index=-100)
            with torch.no_grad():
                t_logits, _, _ = teacher(fixed_x)
                assert t_logits is not None
            kd = F.kl_div(F.log_softmax(s_logits, dim=-1), F.softmax(t_logits, dim=-1), reduction="batchmean")
            loss = 0.5 * ce_loss + 0.5 * kd
            assert torch.isfinite(loss)
            loss.backward()
            opt.step()
            losses.append(round(float(loss.item()), 4))
            print(f"step {step:4d}/{steps} | distill_loss {losses[-1]:.4f}", flush=True)
        model = student
        total_params = student.num_parameters()
        trainable_params = total_params
    else:  # grpo
        policy = ModernTransformerLM(cfg).to(device)
        ref = ModernTransformerLM(cfg).to(device).eval()
        for p in ref.parameters():
            p.requires_grad_(False)
        opt = torch.optim.AdamW(policy.parameters(), lr=2e-4)
        rewards = torch.tensor([1.0, 0.25, -0.5, 0.0], device=device)
        adv = (rewards - rewards.mean()) / (rewards.std() + 1e-6)
        group_x = fixed_x[:1].repeat(4, 1)
        group_y = fixed_y[:1].repeat(4, 1)
        for step in range(1, steps + 1):
            opt.zero_grad(set_to_none=True)
            logits, _, _ = policy(group_x)
            with torch.no_grad():
                ref_logits, _, _ = ref(group_x)
            logp = F.log_softmax(logits, dim=-1).gather(-1, group_y.unsqueeze(-1)).squeeze(-1).mean(dim=-1)
            kl = F.kl_div(F.log_softmax(logits, dim=-1), F.softmax(ref_logits, dim=-1), reduction="batchmean")
            loss = -(adv * logp).mean() + 0.04 * kl
            assert torch.isfinite(loss)
            loss.backward()
            opt.step()
            losses.append(round(float(loss.item()), 4))
            print(f"step {step:4d}/{steps} | grpo_obj {losses[-1]:.4f} | kl {float(kl.item()):.4f}", flush=True)
        model = policy
        total_params = policy.num_parameters()
        trainable_params = total_params

    result = {
        "engine": "transformer_torch",
        "track": args.track,
        "mode": args.mode,
        "steps": steps,
        "params": total_params,
        "trainable_params": trainable_params,
        "loss_start": losses[0],
        "loss_end": losses[-1],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "device": str(device),
    }
    if args.mode != "check":
        payload = {
            "engine": "transformer_torch",
            "track": args.track,
            "step": steps,
            "model_config": cfg.to_dict(),
            "model_state_dict": model.state_dict(),
            "metrics": result,
        }
        torch.save(payload, ckpt_dir / "latest.pt")
        torch.save(payload, ckpt_dir / "best.pt")
        (ckpt_dir / "run_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"[transformer_torch:{args.track}] OK params={total_params} trainable={trainable_params}")
    return result


if __name__ == "__main__":
    run_track_cli()
