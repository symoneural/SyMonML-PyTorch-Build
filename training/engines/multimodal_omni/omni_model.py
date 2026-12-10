#!/usr/bin/env python3
"""
training/engines/multimodal_omni/omni_model.py — Multimodal Vision + Audio + Text Engine
=======================================================================================
Unified multimodal encoder-fusion transformer supporting:
  - Vision-Language (`symon-12b-vision`): Conv2d patch embeddings + RMSNorm projector
  - Voice + Vision + Text Thinker-Talker (`symon-7b-omni`): Mel-spectrogram Conv1d bridge
    plus discrete audio token prediction head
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
class OmniConfig:
    vocab_size: int = 50304
    audio_vocab_size: int = 1024
    context_len: int = 512
    d_model: int = 256
    n_layers: int = 4
    n_heads: int = 4
    n_kv_heads: int = 2
    image_size: int = 64
    patch_size: int = 16
    mel_bins: int = 40
    enable_audio: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OmniConfig":
        fields = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in fields})


class _OmniBlock(nn.Module):
    def __init__(self, cfg: OmniConfig) -> None:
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


class OmniTransformerLM(nn.Module):
    def __init__(self, cfg: OmniConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.token_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.vision_patch = nn.Conv2d(3, cfg.d_model, kernel_size=cfg.patch_size, stride=cfg.patch_size)
        self.vision_norm = nn.RMSNorm(cfg.d_model)
        self.audio_conv = nn.Conv1d(cfg.mel_bins, cfg.d_model, kernel_size=4, stride=2, padding=1) if cfg.enable_audio else None
        self.audio_norm = nn.RMSNorm(cfg.d_model) if cfg.enable_audio else None
        self.blocks = nn.ModuleList([_OmniBlock(cfg) for _ in range(cfg.n_layers)])
        self.final_norm = nn.RMSNorm(cfg.d_model)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        self.lm_head.weight = self.token_emb.weight
        self.talker_head = nn.Linear(cfg.d_model, cfg.audio_vocab_size, bias=False) if cfg.enable_audio else None

    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def encode_image(self, images: torch.Tensor) -> torch.Tensor:
        patches = self.vision_patch(images).flatten(2).transpose(1, 2)
        return self.vision_norm(patches)

    def encode_audio(self, mels: torch.Tensor) -> torch.Tensor:
        assert self.audio_conv is not None and self.audio_norm is not None
        feats = F.gelu(self.audio_conv(mels)).transpose(1, 2)
        return self.audio_norm(feats)

    def forward(
        self,
        idx: torch.Tensor,
        *,
        images: torch.Tensor | None = None,
        audio_mels: torch.Tensor | None = None,
        targets: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor | None, torch.Tensor | None]:
        parts: list[torch.Tensor] = []
        if images is not None:
            parts.append(self.encode_image(images))
        if audio_mels is not None and self.audio_conv is not None:
            parts.append(self.encode_audio(audio_mels))
        txt_emb = self.token_emb(idx)
        parts.append(txt_emb)

        x = torch.cat(parts, dim=1)
        for blk in self.blocks:
            x = blk(x)
        x = self.final_norm(x)

        txt_len = idx.size(1)
        txt_hidden = x[:, -txt_len:, :]
        logits = self.lm_head(txt_hidden)
        talker_logits = self.talker_head(txt_hidden) if self.talker_head is not None else None
        loss = None
        if targets is not None:
            loss = F.cross_entropy(logits.view(-1, logits.size(-1)), targets.view(-1), ignore_index=-100)
        return logits, loss, talker_logits


def run_omni_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Symon Multimodal Omni Engine")
    parser.add_argument("--mode", choices=("check", "smoke", "train"), default="check")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--no-audio", action="store_true")
    args = parser.parse_args(argv)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cfg = OmniConfig(
        vocab_size=2048,
        d_model=128,
        n_layers=2,
        n_heads=4,
        n_kv_heads=2,
        image_size=32,
        patch_size=16,
        mel_bins=32,
        enable_audio=not args.no_audio,
    )
    model = OmniTransformerLM(cfg).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-4)

    ckpt_dir = args.model_dir / "checkpoints"
    runs_dir = args.model_dir / "runs"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    steps = 2 if args.mode == "check" else max(2, int(args.steps))
    torch.manual_seed(42)
    fixed_img = torch.randn(2, 3, cfg.image_size, cfg.image_size, device=device)
    fixed_audio = torch.randn(2, cfg.mel_bins, 16, device=device) if cfg.enable_audio else None
    fixed_x = torch.randint(0, cfg.vocab_size, (2, 24), device=device)
    fixed_y = torch.roll(fixed_x, shifts=-1, dims=1)

    t0 = time.perf_counter()
    losses: list[float] = []
    for step in range(1, steps + 1):
        opt.zero_grad(set_to_none=True)
        _, loss, talker_logits = model(fixed_x, images=fixed_img, audio_mels=fixed_audio, targets=fixed_y)
        assert loss is not None and torch.isfinite(loss)
        if cfg.enable_audio:
            assert talker_logits is not None
        loss.backward()
        opt.step()
        losses.append(round(float(loss.item()), 4))
        if step == 1 or step == steps or step % 5 == 0:
            print(f"step {step:4d}/{steps} | loss {losses[-1]:.4f} | audio={cfg.enable_audio} | device={device.type}", flush=True)

    result = {
        "engine": "multimodal_omni",
        "mode": args.mode,
        "steps": steps,
        "params": model.num_parameters(),
        "audio_enabled": cfg.enable_audio,
        "loss_start": losses[0],
        "loss_end": losses[-1],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "device": str(device),
    }
    if args.mode != "check":
        payload = {
            "engine": "multimodal_omni",
            "step": steps,
            "model_config": cfg.to_dict(),
            "model_state_dict": model.state_dict(),
            "metrics": result,
        }
        torch.save(payload, ckpt_dir / "latest.pt")
        torch.save(payload, ckpt_dir / "best.pt")
        (ckpt_dir / "run_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"[multimodal_omni] OK params={result['params']} loss {result['loss_start']} -> {result['loss_end']}")
    return result


if __name__ == "__main__":
    run_omni_cli()
