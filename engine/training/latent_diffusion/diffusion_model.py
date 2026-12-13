#!/usr/bin/env python3
"""
engine/training/latent_diffusion/diffusion_model.py
====================================================
First-party PyTorch Latent Diffusion Engine for Symon Imager Wave C models (REV 03):
  - `generate` (`symon-generate`, Wave C · ASAP #3) — trains & exports common
    `symon_vae_core.safetensors` + `symon_unet_core.safetensors`
  - `restyle`  (`symon-restyle`,  Wave C · ASAP #4) — warm-starts directly from `symon-generate` core `.safetensors`
  - `repair`   (`symon-repair`,   Wave C)           — warm-starts from the same core & guarantees bit-identical unmasked regions
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

_HERE = Path(__file__).resolve().parent
_STACK_ROOT = _HERE.parents[2]
SHARED_CORE_DIR = _STACK_ROOT / "training" / "cores" / "latent_diffusion"
LEGACY_SHARED_CORE_DIR = _STACK_ROOT / "training" / "engines" / "latent_diffusion" / "core"


@dataclass
class DiffusionTaskSpec:
    model_id: str
    io_signature: str
    build_wave: str
    priority: int


TASK_SPECS: dict[str, DiffusionTaskSpec] = {
    "generate": DiffusionTaskSpec("symon-generate", "TEXT -> IMAGE", "C / LATER", 3),
    "restyle": DiffusionTaskSpec("symon-restyle", "IMAGE -> IMAGE", "C / LATER", 4),
    "repair": DiffusionTaskSpec("symon-repair", "MASKED -> IMAGE", "C / LATER", 9),
}


class CompactLatentVAE(nn.Module):
    """Shared 4x spatial downsampling ConvVAE across generate, restyle, and repair."""

    def __init__(self, latent_ch: int = 4, base_ch: int = 24) -> None:
        super().__init__()
        self.enc = nn.Sequential(
            nn.Conv2d(3, base_ch, kernel_size=3, stride=2, padding=1),
            nn.SiLU(),
            nn.Conv2d(base_ch, base_ch * 2, kernel_size=3, stride=2, padding=1),
            nn.SiLU(),
            nn.Conv2d(base_ch * 2, latent_ch, kernel_size=3, padding=1),
        )
        self.dec = nn.Sequential(
            nn.Conv2d(latent_ch, base_ch * 2, kernel_size=3, padding=1),
            nn.SiLU(),
            nn.ConvTranspose2d(base_ch * 2, base_ch, kernel_size=4, stride=2, padding=1),
            nn.SiLU(),
            nn.ConvTranspose2d(base_ch, 3, kernel_size=4, stride=2, padding=1),
            nn.Sigmoid(),
        )

    def encode(self, x: torch.Tensor) -> torch.Tensor:
        return self.enc(x)

    def decode(self, z: torch.Tensor) -> torch.Tensor:
        return self.dec(z)


def _sinusoidal_time_emb(t: torch.Tensor, dim: int = 64) -> torch.Tensor:
    half = dim // 2
    freqs = torch.exp(-math.log(10000.0) * torch.arange(half, device=t.device, dtype=torch.float32) / max(1, half))
    args = t.float().unsqueeze(1) * freqs.unsqueeze(0)
    return torch.cat([torch.sin(args), torch.cos(args)], dim=-1)


class _CondResBlock(nn.Module):
    def __init__(self, ch: int, cond_dim: int) -> None:
        super().__init__()
        self.norm1 = nn.GroupNorm(4, ch)
        self.conv1 = nn.Conv2d(ch, ch, kernel_size=3, padding=1)
        self.cond_proj = nn.Linear(cond_dim, ch * 2)
        self.norm2 = nn.GroupNorm(4, ch)
        self.conv2 = nn.Conv2d(ch, ch, kernel_size=3, padding=1)

    def forward(self, x: torch.Tensor, cond: torch.Tensor) -> torch.Tensor:
        scale, shift = self.cond_proj(cond).chunk(2, dim=-1)
        h = self.conv1(F.silu(self.norm1(x)))
        h = h * (1.0 + scale[:, :, None, None]) + shift[:, :, None, None]
        h = self.conv2(F.silu(self.norm2(h)))
        return x + h


class ConditionedLatentUNet(nn.Module):
    """Shared time + prompt/style/mask conditioned latent UNet denoiser."""

    def __init__(
        self,
        in_ch: int = 9,
        latent_ch: int = 4,
        base_ch: int = 32,
        cond_dim: int = 64,
        vocab_buckets: int = 256,
        n_styles: int = 4,
    ) -> None:
        super().__init__()
        self.cond_dim = cond_dim
        self.text_emb = nn.EmbeddingBag(vocab_buckets, cond_dim, mode="mean")
        self.style_emb = nn.Embedding(n_styles, cond_dim)
        self.time_mlp = nn.Sequential(
            nn.Linear(cond_dim, cond_dim),
            nn.SiLU(),
            nn.Linear(cond_dim, cond_dim),
        )
        self.in_conv = nn.Conv2d(in_ch, base_ch, kernel_size=3, padding=1)
        self.down1 = _CondResBlock(base_ch, cond_dim)
        self.pool = nn.Conv2d(base_ch, base_ch * 2, kernel_size=2, stride=2)
        self.mid = _CondResBlock(base_ch * 2, cond_dim)
        self.up = nn.ConvTranspose2d(base_ch * 2, base_ch, kernel_size=2, stride=2)
        self.up1 = _CondResBlock(base_ch, cond_dim)
        self.out_conv = nn.Conv2d(base_ch, latent_ch, kernel_size=3, padding=1)

    def encode_cond(
        self,
        t: torch.Tensor,
        *,
        prompt_ids: torch.Tensor | None = None,
        style_ids: torch.Tensor | None = None,
    ) -> torch.Tensor:
        cond = self.time_mlp(_sinusoidal_time_emb(t, self.cond_dim))
        if prompt_ids is not None:
            cond = cond + self.text_emb(prompt_ids)
        if style_ids is not None:
            cond = cond + self.style_emb(style_ids)
        return cond

    def forward(
        self,
        z_noisy: torch.Tensor,
        t: torch.Tensor,
        *,
        spatial_cond: torch.Tensor | None = None,
        mask_or_edge: torch.Tensor | None = None,
        prompt_ids: torch.Tensor | None = None,
        style_ids: torch.Tensor | None = None,
    ) -> torch.Tensor:
        if spatial_cond is None:
            spatial_cond = torch.zeros_like(z_noisy)
        if mask_or_edge is None:
            mask_or_edge = torch.zeros((z_noisy.size(0), 1, z_noisy.size(2), z_noisy.size(3)), device=z_noisy.device, dtype=z_noisy.dtype)
        x = torch.cat([z_noisy, spatial_cond, mask_or_edge], dim=1)
        cond = self.encode_cond(t, prompt_ids=prompt_ids, style_ids=style_ids)
        h0 = self.down1(self.in_conv(x), cond)
        hm = self.mid(self.pool(h0), cond)
        hu = self.up1(self.up(hm) + h0, cond)
        return self.out_conv(hu)


class FirstPartyLatentDiffusion(nn.Module):
    """Unified VAE + ConditionedLatentUNet pipeline supporting generate, restyle, and repair."""

    def __init__(self, n_timesteps: int = 32) -> None:
        super().__init__()
        self.vae = CompactLatentVAE(latent_ch=4, base_ch=24)
        self.unet = ConditionedLatentUNet(in_ch=9, latent_ch=4, base_ch=32, cond_dim=64)
        self.n_timesteps = n_timesteps
        betas = torch.linspace(1e-4, 0.02, n_timesteps)
        self.register_buffer("alphas_cumprod", torch.cumprod(1.0 - betas, dim=0))

    @torch.no_grad()
    def sample_image(
        self,
        batch_size: int,
        latent_hw: int = 16,
        *,
        spatial_cond: torch.Tensor | None = None,
        mask_or_edge: torch.Tensor | None = None,
        prompt_ids: torch.Tensor | None = None,
        style_ids: torch.Tensor | None = None,
        orig_images: torch.Tensor | None = None,
        pixel_mask: torch.Tensor | None = None,
        seed: int = 0,
        device: torch.device | str = "cpu",
    ) -> torch.Tensor:
        g = torch.Generator(device="cpu").manual_seed(seed)
        z = torch.randn((batch_size, 4, latent_hw, latent_hw), generator=g).to(device)
        for step in (self.n_timesteps - 1, self.n_timesteps // 2, 0):
            t = torch.full((batch_size,), step, dtype=torch.long, device=device)
            eps = self.unet(
                z,
                t,
                spatial_cond=spatial_cond,
                mask_or_edge=mask_or_edge,
                prompt_ids=prompt_ids,
                style_ids=style_ids,
            )
            alpha_bar = self.alphas_cumprod[step].view(1, 1, 1, 1)
            z = ((z - (1.0 - alpha_bar).sqrt() * eps) / alpha_bar.sqrt().clamp(min=1e-3)).clamp(-4.0, 4.0)
        decoded = self.vae.decode(z).clamp(0.0, 1.0)
        if orig_images is not None and pixel_mask is not None:
            keep_mask = (pixel_mask < 0.5)
            out_u8 = (decoded * 255.0).round().to(torch.uint8)
            orig_u8 = (orig_images.clamp(0.0, 1.0) * 255.0).round().to(torch.uint8)
            comp_u8 = torch.where(keep_mask.expand_as(out_u8), orig_u8, out_u8)
            return comp_u8.float() / 255.0
        return decoded


def load_diffusion_core_safetensors(model: FirstPartyLatentDiffusion, core_dir: Path) -> int:
    """Load shared VAE + UNet core `.safetensors` weights into `model`."""
    from safetensors.torch import load_file

    loaded = 0
    for submod, fname in ((model.vae, "symon_vae_core.safetensors"), (model.unet, "symon_unet_core.safetensors")):
        p = core_dir / fname if core_dir.is_dir() else (core_dir if core_dir.name == fname else None)
        if p is None or not p.is_file():
            continue
        src = load_file(str(p), device="cpu")
        dst = submod.state_dict()
        matched: dict[str, torch.Tensor] = {}
        for k, target_t in dst.items():
            if k in src and tuple(src[k].shape) == tuple(target_t.shape):
                matched[k] = src[k].to(dtype=target_t.dtype, device=target_t.device)
                loaded += 1
        if matched:
            submod.load_state_dict(matched, strict=False)
    return loaded


def export_diffusion_core_safetensors(
    model: FirstPartyLatentDiffusion,
    model_dir: Path,
    source_model_id: str,
    shared_dir: Path | None = None,
) -> dict[str, Path]:
    """Export reusable `symon_vae_core.safetensors` & `symon_unet_core.safetensors`."""
    from safetensors.torch import save_file

    exp_dir = model_dir / "exports"
    exp_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for submod, fname in ((model.vae, "symon_vae_core.safetensors"), (model.unet, "symon_unet_core.safetensors")):
        state = {k: v.detach().cpu().to(torch.bfloat16).contiguous() for k, v in submod.state_dict().items()}
        meta = {"core": fname, "source_model": source_model_id, "engine": "latent_diffusion"}
        local_p = exp_dir / fname
        save_file(state, str(local_p), metadata=meta)
        paths[fname] = local_p
        if shared_dir is not None:
            shared_dir.mkdir(parents=True, exist_ok=True)
            dst = shared_dir / fname
            tmp = dst.with_suffix(".safetensors.tmp")
            save_file(state, str(tmp), metadata=meta)
            tmp.replace(dst)
    return paths


def _sobel_edge_map(img: torch.Tensor) -> torch.Tensor:
    gray = img.mean(dim=1, keepdim=True)
    gx = F.pad(gray[:, :, :, 1:] - gray[:, :, :, :-1], (0, 1, 0, 0))
    gy = F.pad(gray[:, :, 1:, :] - gray[:, :, :-1, :], (0, 0, 0, 1))
    return torch.sqrt(gx * gx + gy * gy + 1e-8)


def _prompt_hash_tokens(prompts: list[str], device: torch.device | str) -> torch.Tensor:
    rows = []
    for text in prompts:
        words = (text.lower().split() or ["object"])[:6]
        toks = [sum(ord(c) for c in w) % 256 for w in words]
        while len(toks) < 6:
            toks.append(toks[-1])
        rows.append(toks)
    return torch.tensor(rows, dtype=torch.long, device=device)


def _sample_synthetic_diffusion_batch(
    batch_size: int = 4,
    size: int = 64,
    *,
    split: str = "train",
    seed: int = 0,
    device: torch.device | str = "cpu",
) -> dict[str, Any]:
    rng = np.random.default_rng(seed + (70_000 if split == "val" else 0))
    prompts_train = ["blue plate badge", "amber warning panel", "silver motor casing", "green relay housing"]
    prompts_val = ["amber motor badge", "green warning casing", "blue relay plate", "silver panel housing"]
    prompts, style_ids, imgs, masks = [], [], [], []

    for i in range(batch_size):
        arr = np.zeros((size, size, 3), dtype=np.float32)
        bg = rng.uniform(0.12, 0.28, size=3).astype(np.float32)
        fg = rng.uniform(0.55, 0.92, size=3).astype(np.float32)
        arr[:, :] = bg
        cx = int(rng.integers(size // 4, size * 3 // 4))
        cy = int(rng.integers(size // 4, size * 3 // 4))
        rad = int(rng.integers(size // 6, size // 3))
        yy, xx = np.ogrid[:size, :size]
        arr[((xx - cx) ** 2 + (yy - cy) ** 2) <= rad ** 2] = fg

        pool = prompts_train if split == "train" else prompts_val
        prompts.append(pool[(i + int(rng.integers(0, 4))) % len(pool)])
        style_ids.append(i % 4)
        imgs.append(torch.from_numpy(arr).permute(2, 0, 1).contiguous())

        m = np.zeros((1, size, size), dtype=np.float32)
        mx0, my0 = max(4, cx - rad // 2), max(4, cy - rad // 2)
        mx1, my1 = min(size - 4, mx0 + 16), min(size - 4, my0 + 12)
        m[:, my0:my1, mx0:mx1] = 1.0
        masks.append(torch.from_numpy(m))

    clean = torch.stack(imgs).to(device)
    pix_mask = torch.stack(masks).to(device)
    masked = clean * (1.0 - pix_mask) + 0.5 * pix_mask
    return {
        "images": clean,
        "masked_images": masked,
        "pixel_mask": pix_mask,
        "prompt_ids": _prompt_hash_tokens(prompts, device),
        "prompts": prompts,
        "style_ids": torch.tensor(style_ids, dtype=torch.long, device=device),
    }


def _compute_diffusion_step(
    task: str,
    model: FirstPartyLatentDiffusion,
    *,
    split: str = "train",
    seed: int = 0,
    batch_size: int = 4,
    device: torch.device | str = "cpu",
) -> tuple[torch.Tensor, dict[str, float]]:
    b = _sample_synthetic_diffusion_batch(batch_size, 64, split=split, seed=seed, device=device)
    img = b["images"]
    z0 = model.vae.encode(img)
    vae_loss = F.l1_loss(model.vae.decode(z0), img)

    t = torch.randint(0, model.n_timesteps, (img.size(0),), device=device)
    noise = torch.randn_like(z0)
    alpha_bar = model.alphas_cumprod[t].view(-1, 1, 1, 1)
    z_noisy = alpha_bar.sqrt() * z0.detach() + (1.0 - alpha_bar).sqrt() * noise

    if task == "generate":
        eps_pred = model.unet(z_noisy, t, prompt_ids=b["prompt_ids"])
    elif task == "restyle":
        edge = F.interpolate(_sobel_edge_map(img), size=z0.shape[-2:], mode="bilinear", align_corners=False)
        eps_pred = model.unet(z_noisy, t, spatial_cond=z0.detach(), mask_or_edge=edge, style_ids=b["style_ids"])
    elif task == "repair":
        z_masked = model.vae.encode(b["masked_images"]).detach()
        m_lat = F.interpolate(b["pixel_mask"], size=z0.shape[-2:], mode="nearest")
        eps_pred = model.unet(z_noisy, t, spatial_cond=z_masked, mask_or_edge=m_lat)
    else:
        raise ValueError(f"Unsupported latent_diffusion task: {task}")

    diff_loss = F.mse_loss(eps_pred, noise)
    return diff_loss + 0.5 * vae_loss, {"diff_mse": round(float(diff_loss.item()), 4), "vae_l1": round(float(vae_loss.item()), 4)}


@torch.no_grad()
def evaluate_held_out(task: str, model: FirstPartyLatentDiffusion, *, device: torch.device | str = "cpu") -> dict[str, Any]:
    model.eval()
    b = _sample_synthetic_diffusion_batch(4, 64, split="val", seed=999, device=device)

    if task == "generate":
        gen_a = model.sample_image(4, 16, prompt_ids=b["prompt_ids"], seed=11, device=device)
        gen_b = model.sample_image(4, 16, prompt_ids=b["prompt_ids"], seed=22, device=device)
        return {
            "task": task,
            "prompt_sample_shape": list(gen_a.shape),
            "cross_seed_diversity_l1": round(float(F.l1_loss(gen_a, gen_b).item()), 4),
            "unseen_prompts": b["prompts"],
        }

    if task == "restyle":
        z_src = model.vae.encode(b["images"])
        edge = F.interpolate(_sobel_edge_map(b["images"]), size=z_src.shape[-2:], mode="bilinear", align_corners=False)
        out = model.sample_image(4, 16, spatial_cond=z_src, mask_or_edge=edge, style_ids=b["style_ids"], seed=33, device=device)
        sil_corr = float(F.cosine_similarity(_sobel_edge_map(out).flatten(1), _sobel_edge_map(b["images"]).flatten(1)).mean().item())
        return {"task": task, "silhouette_edge_corr": round(sil_corr, 4), "style_presets_tested": 4}

    if task == "repair":
        z_masked = model.vae.encode(b["masked_images"])
        m_lat = F.interpolate(b["pixel_mask"], size=z_masked.shape[-2:], mode="nearest")
        repaired = model.sample_image(
            4,
            16,
            spatial_cond=z_masked,
            mask_or_edge=m_lat,
            orig_images=b["images"],
            pixel_mask=b["pixel_mask"],
            seed=44,
            device=device,
        )
        orig_u8 = (b["images"] * 255.0).round().to(torch.uint8)
        rep_u8 = (repaired * 255.0).round().to(torch.uint8)
        keep_mask = (b["pixel_mask"] < 0.5).expand_as(orig_u8)
        return {
            "task": task,
            "outside_mask_bit_identical": bool(torch.equal(rep_u8[keep_mask], orig_u8[keep_mask])),
            "inside_mask_mean_l1": round(float(F.l1_loss(repaired * b["pixel_mask"], b["images"] * b["pixel_mask"]).item()), 4),
        }

    raise ValueError(f"Unsupported task: {task}")


def export_diffusion_model(
    task: str,
    model: FirstPartyLatentDiffusion,
    model_dir: Path,
    *,
    export_shared_core: bool = True,
) -> dict[str, Path]:
    from safetensors.torch import save_file

    spec = TASK_SPECS[task]
    exp_dir = model_dir / "exports"
    exp_dir.mkdir(parents=True, exist_ok=True)
    out_path = exp_dir / f"{spec.model_id}.safetensors"
    state = {k: v.detach().cpu().to(torch.bfloat16).contiguous() for k, v in model.state_dict().items()}
    save_file(state, str(out_path), metadata={"model_id": spec.model_id, "task": task, "engine": "latent_diffusion"})
    core_paths = export_diffusion_core_safetensors(
        model,
        model_dir,
        spec.model_id,
        shared_dir=SHARED_CORE_DIR if export_shared_core else None,
    )
    manifest = {
        "model_id": spec.model_id,
        "task": task,
        "engine": "latent_diffusion",
        "io_signature": spec.io_signature,
        "build_wave": spec.build_wave,
        "priority": spec.priority,
        "artifact": out_path.name,
        "vae_core": core_paths["symon_vae_core.safetensors"].name,
        "unet_core": core_paths["symon_unet_core.safetensors"].name,
        "size_mb": round(out_path.stat().st_size / (1024**2), 3),
        "params": sum(p.numel() for p in model.parameters()),
    }
    (exp_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"model": out_path, **core_paths}


def run_latent_diffusion_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Symon Latent Diffusion Engine with Shared VAE+UNet Core (.safetensors)")
    parser.add_argument("--task", choices=tuple(TASK_SPECS.keys()), required=True)
    parser.add_argument("--mode", choices=("check", "smoke", "train", "eval", "export"), default="check")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--init-from-core", type=Path, default=None)
    parser.add_argument("--no-publish-shared-core", action="store_true")
    parser.add_argument("--no-bf16", action="store_true")
    parser.add_argument("--compile", action="store_true")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    args = parser.parse_args(argv)

    dev_choice = os.environ.get("SYMON_TRAINING_DEVICE", "auto").lower() if args.device == "auto" else args.device
    device = torch.device("cpu" if dev_choice == "cpu" else ("cuda" if (dev_choice == "cuda" or torch.cuda.is_available()) else "cpu"))
    use_bf16 = device.type == "cuda" and (not args.no_bf16)
    if device.type == "cuda":
        torch.set_float32_matmul_precision("high")

    model = FirstPartyLatentDiffusion().to(device)
    core_tensors_loaded = 0
    core_src = args.init_from_core
    if core_src is None and args.mode != "check":
        for cand in (SHARED_CORE_DIR, LEGACY_SHARED_CORE_DIR):
            if cand.is_dir():
                core_src = cand
                break
    if core_src is not None and Path(core_src).exists():
        core_tensors_loaded = load_diffusion_core_safetensors(model, Path(core_src))
    if args.compile and args.mode != "check":
        model = torch.compile(model)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, fused=(device.type == "cuda"))
    ckpt_dir = args.model_dir / "checkpoints"
    runs_dir = args.model_dir / "runs"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    latest_ckpt = ckpt_dir / "latest.pt"
    if args.mode in ("eval", "export") and latest_ckpt.is_file():
        ckpt = torch.load(latest_ckpt, map_location="cpu", weights_only=False)
        model.load_state_dict(ckpt["model_state_dict"])

    steps = 2 if args.mode == "check" else (0 if args.mode in ("eval", "export") else max(2, int(args.steps)))
    losses: list[float] = []
    t0 = time.perf_counter()

    for step in range(1, steps + 1):
        model.train()
        opt.zero_grad(set_to_none=True)
        amp_ctx = torch.amp.autocast("cuda", dtype=torch.bfloat16) if use_bf16 else contextlib.nullcontext()
        with amp_ctx:
            loss, metrics = _compute_diffusion_step(
                args.task,
                model,
                split="train",
                seed=step,
                batch_size=max(1, args.batch_size),
                device=device,
            )
        assert torch.isfinite(loss), f"Non-finite diffusion loss at step {step}"
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        lval = round(float(loss.item()), 4)
        losses.append(lval)
        if step == 1 or step == steps or step % 5 == 0:
            print(
                f"step {step:4d}/{steps} | loss {lval:.4f} | lr {args.lr:.2e} | diff_mse={metrics['diff_mse']} | core_loaded={core_tensors_loaded} | device={device.type}",
                flush=True,
            )

    raw_m = getattr(model, "_orig_mod", model)
    if args.mode != "check" and steps > 0:
        payload = {
            "engine": "latent_diffusion",
            "task": args.task,
            "step": steps,
            "core_tensors_loaded": core_tensors_loaded,
            "model_config": asdict(TASK_SPECS[args.task]),
            "model_state_dict": raw_m.state_dict(),
        }
        torch.save(payload, latest_ckpt)
        torch.save(
            {k: v for k, v in payload.items() if k != "model_state_dict"}
            | {"model_state_dict": {k: v.detach().cpu().to(torch.bfloat16) for k, v in raw_m.state_dict().items()}},
            ckpt_dir / "best.pt",
        )

    held_out = evaluate_held_out(args.task, raw_m, device=device)
    if args.mode in ("smoke", "train", "eval"):
        (runs_dir / "held_out_eval.json").write_text(json.dumps(held_out, indent=2) + "\n", encoding="utf-8")

    exports = (
        export_diffusion_model(args.task, raw_m, args.model_dir, export_shared_core=(not args.no_publish_shared_core))
        if args.mode in ("smoke", "train", "export")
        else None
    )
    result = {
        "engine": "latent_diffusion",
        "task": args.task,
        "model_id": TASK_SPECS[args.task].model_id,
        "mode": args.mode,
        "steps_run": steps,
        "params": sum(p.numel() for p in raw_m.parameters()),
        "core_tensors_loaded": core_tensors_loaded,
        "loss_start": losses[0] if losses else None,
        "loss_end": losses[-1] if losses else None,
        "held_out": held_out,
        "export_path": str(exports["model"]) if exports else None,
        "vae_core_path": str(exports["symon_vae_core.safetensors"]) if exports else None,
        "unet_core_path": str(exports["symon_unet_core.safetensors"]) if exports else None,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "device": str(device),
    }
    if args.mode != "check":
        (ckpt_dir / "run_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"[latent_diffusion:{args.task}] OK params={result['params']} core_loaded={core_tensors_loaded} held_out={json.dumps(held_out)}", flush=True)
    return result


if __name__ == "__main__":
    run_latent_diffusion_cli()
