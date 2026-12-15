#!/usr/bin/env python3
"""
engine/training/vision_cnn/vision_cnn_model.py
=================================================
First-party PyTorch engine for one-pass Symon Imager & Vision models (REV 03).

Every model in `vision_cnn` shares the identical `SymonVisionStem` feature trunk
(`self.core`), enabling **Symon Core** weight transfer via portable `.safetensors`:
  - `sticker` (`symon-sticker`, Wave A · ASAP #1) exports `symon_vision_core.safetensors`
  - `upscale` (`symon-upscale`, Wave B · ASAP #2) warm-starts directly via `--init-from-core`
  - `restore`, `read`, `inspect`, and `compare` also load/save `self.core` identically.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

_HERE = Path(__file__).resolve().parent
_STACK_ROOT = _HERE.parents[2]
SHARED_CORE_PATH = _STACK_ROOT / "training" / "cores" / "vision_cnn" / "symon_vision_core.safetensors"
LEGACY_SHARED_CORE_PATH = _STACK_ROOT / "training" / "engines" / "vision_cnn" / "core" / "symon_vision_core.safetensors"
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from vision_datasets import (  # noqa: E402
    OCR_VOCAB_SIZE,
    decode_ctc_greedy,
    enforce_commercial_dataset_policy,
    sample_compare_batch,
    sample_inspect_batch,
    sample_ocr_batch,
    sample_restore_batch,
    sample_sticker_batch,
    sample_upscale_batch,
)


class _SimpleGate(nn.Module):
    """Gated residual channel split multiplicative nonlinearity."""

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x1, x2 = x.chunk(2, dim=1)
        return x1 * x2


class NAFBlock(nn.Module):
    """Lightweight nonlinear-activation-free residual block with Simplified Channel Attention."""

    def __init__(self, channels: int) -> None:
        super().__init__()
        self.norm1 = nn.GroupNorm(1, channels)
        self.pw1 = nn.Conv2d(channels, channels * 2, kernel_size=1)
        self.dw = nn.Conv2d(channels * 2, channels * 2, kernel_size=3, padding=1, groups=channels * 2)
        self.sg = _SimpleGate()
        self.sca = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Conv2d(channels, channels, kernel_size=1),
        )
        self.pw2 = nn.Conv2d(channels, channels, kernel_size=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = self.dw(self.pw1(self.norm1(x)))
        y = self.sg(y)
        y = y * self.sca(y)
        return x + self.pw2(y)


class SymonVisionStem(nn.Module):
    """Unified Symon Core CNN trunk shared by all 6 `vision_cnn` models for `.safetensors` reuse."""

    def __init__(self, width: int = 32) -> None:
        super().__init__()
        self.width = width
        self.stem = nn.Conv2d(3, width, kernel_size=3, padding=1)
        self.enc1 = nn.Sequential(NAFBlock(width), NAFBlock(width))
        self.down1 = nn.Conv2d(width, width * 2, kernel_size=2, stride=2)
        self.enc2 = nn.Sequential(NAFBlock(width * 2), NAFBlock(width * 2))

    def forward_features(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        f1 = self.enc1(self.stem(x))
        f2 = self.enc2(self.down1(f1))
        return f1, f2


class _UNetDecoder(nn.Module):
    """Shared bottleneck + skip-connected U-Net decoder consuming `SymonVisionStem` features."""

    def __init__(self, width: int, out_channels: int) -> None:
        super().__init__()
        self.down2 = nn.Conv2d(width * 2, width * 4, kernel_size=2, stride=2)
        self.mid = nn.Sequential(NAFBlock(width * 4), NAFBlock(width * 4))
        self.up2 = nn.ConvTranspose2d(width * 4, width * 2, kernel_size=2, stride=2)
        self.dec2 = nn.Sequential(nn.Conv2d(width * 4, width * 2, kernel_size=1), NAFBlock(width * 2))
        self.up1 = nn.ConvTranspose2d(width * 2, width, kernel_size=2, stride=2)
        self.dec1 = nn.Sequential(nn.Conv2d(width * 2, width, kernel_size=1), NAFBlock(width))
        self.head = nn.Conv2d(width, out_channels, kernel_size=3, padding=1)

    def forward(self, f1: torch.Tensor, f2: torch.Tensor) -> torch.Tensor:
        m = self.mid(self.down2(f2))
        d2 = self.dec2(torch.cat([self.up2(m), f2], dim=1))
        d1 = self.dec1(torch.cat([self.up1(d2), f1], dim=1))
        return self.head(d1)


class NAFStyleRestoreNet(nn.Module):
    """Direct residual restoration network (`symon-restore`) atop shared `SymonVisionStem`."""

    def __init__(self, width: int = 32) -> None:
        super().__init__()
        self.core = SymonVisionStem(width=width)
        self.decoder = _UNetDecoder(width=width, out_channels=3)

    def forward(self, noisy: torch.Tensor) -> torch.Tensor:
        f1, f2 = self.core.forward_features(noisy)
        return (noisy + self.decoder(f1, f2)).clamp(0.0, 1.0)


class ResidualSR2xNet(nn.Module):
    """Deterministic 2x super-resolution CNN (`symon-upscale`) atop shared `SymonVisionStem`."""

    def __init__(self, width: int = 32, n_blocks: int = 4) -> None:
        super().__init__()
        self.core = SymonVisionStem(width=width)
        self.body = nn.Sequential(*[NAFBlock(width) for _ in range(n_blocks)])
        self.upsample = nn.Sequential(
            nn.Conv2d(width, width * 4, kernel_size=3, padding=1),
            nn.PixelShuffle(2),
            nn.Conv2d(width, 3, kernel_size=3, padding=1),
        )

    def forward(self, lr: torch.Tensor) -> torch.Tensor:
        bicubic = F.interpolate(lr, scale_factor=2, mode="bicubic", align_corners=False)
        f1, _ = self.core.forward_features(lr)
        feat = f1 + self.body(f1)
        return (bicubic + self.upsample(feat)).clamp(0.0, 1.0)


def apply_deterministic_outline(fg_rgb: torch.Tensor, alpha: torch.Tensor, outline_px: int = 2) -> torch.Tensor:
    """Deterministic post-process adding a clean white sticker outline around the predicted alpha mask."""
    if outline_px <= 0:
        return torch.cat([fg_rgb, alpha], dim=1)
    k = 2 * outline_px + 1
    dilated = F.max_pool2d(alpha, kernel_size=k, stride=1, padding=outline_px)
    border = (dilated - alpha).clamp(0.0, 1.0)
    rgb = (fg_rgb * alpha + border * 1.0).clamp(0.0, 1.0)
    out_alpha = dilated.clamp(0.0, 1.0)
    return torch.cat([rgb, out_alpha], dim=1)


class StickerMattingNet(nn.Module):
    """Foreground segmentation + alpha matting (`symon-sticker`) atop shared `SymonVisionStem`."""

    def __init__(self, width: int = 32) -> None:
        super().__init__()
        self.core = SymonVisionStem(width=width)
        self.decoder = _UNetDecoder(width=width, out_channels=4)

    def forward(self, image: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        f1, f2 = self.core.forward_features(image)
        raw = self.decoder(f1, f2)
        alpha_logits = raw[:, :1, :, :]
        fg_rgb = (image + 0.35 * torch.tanh(raw[:, 1:, :, :])).clamp(0.0, 1.0)
        return alpha_logits, fg_rgb


class OCRLiteCTCNet(nn.Module):
    """Compact non-LLM CNN + BiGRU CTC OCR recognizer (`symon-read`) atop `SymonVisionStem`."""

    def __init__(self, vocab_size: int = OCR_VOCAB_SIZE, width: int = 32) -> None:
        super().__init__()
        hidden = width * 2
        self.core = SymonVisionStem(width=width)
        self.seq_proj = nn.Sequential(
            nn.MaxPool2d((2, 2)),
            NAFBlock(hidden),
            nn.Conv2d(hidden, hidden, kernel_size=3, padding=1),
            nn.GELU(),
        )
        self.rnn = nn.GRU(hidden, hidden // 2, num_layers=1, batch_first=True, bidirectional=True)
        self.classifier = nn.Linear(hidden, vocab_size)

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        _, f2 = self.core.forward_features(images)
        feat = self.seq_proj(f2)
        seq = feat.mean(dim=2).transpose(1, 2).contiguous()  # [B, W', C]
        out, _ = self.rnn(seq)
        return self.classifier(out)


class PatchAnomalyNet(nn.Module):
    """CNN patch-feature encoder + defect map scorer (`symon-inspect`) atop `SymonVisionStem`."""

    def __init__(self, width: int = 32) -> None:
        super().__init__()
        self.core = SymonVisionStem(width=width)
        self.register_buffer("normal_center", torch.zeros(1, width * 2, 1, 1))
        self.map_head = nn.Sequential(
            nn.ConvTranspose2d(width * 2 + 1, width, kernel_size=2, stride=2),
            NAFBlock(width),
            nn.Conv2d(width, 1, kernel_size=1),
        )

    def forward(self, images: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        _, f2 = self.core.forward_features(images)
        dist = torch.norm(f2 - self.normal_center, dim=1, keepdim=True)
        logits = self.map_head(torch.cat([f2, dist], dim=1))
        return logits, f2


class SiameseChangeNet(nn.Module):
    """Paired-image affine alignment + change map decoder (`symon-compare`) atop `SymonVisionStem`."""

    def __init__(self, width: int = 32) -> None:
        super().__init__()
        self.core = SymonVisionStem(width=width)
        self.align_pool = nn.AdaptiveAvgPool2d(1)
        self.align_head = nn.Sequential(
            nn.Linear(width * 4, width * 2),
            nn.GELU(),
            nn.Linear(width * 2, 7),  # 6 affine delta params + alignment_failed logit
        )
        self.diff_head = nn.Sequential(
            nn.ConvTranspose2d(width * 4, width, kernel_size=2, stride=2),
            NAFBlock(width),
            nn.Conv2d(width, 1, kernel_size=1),
        )

    def forward(self, ref_img: torch.Tensor, new_img: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        _, f_ref = self.core.forward_features(ref_img)
        _, f_new = self.core.forward_features(new_img)
        pooled = torch.cat([self.align_pool(f_ref).flatten(1), self.align_pool(f_new).flatten(1)], dim=1)
        align_out = self.align_head(pooled)
        theta_delta = 0.05 * torch.tanh(align_out[:, :6])
        base = torch.tensor([1.0, 0.0, 0.0, 0.0, 1.0, 0.0], device=ref_img.device, dtype=ref_img.dtype).unsqueeze(0)
        theta = (base + theta_delta).view(-1, 2, 3)
        grid = F.affine_grid(theta, f_new.size(), align_corners=False)
        aligned_new = F.grid_sample(f_new, grid, align_corners=False)
        align_fail_logit = align_out[:, 6]
        change_logits = self.diff_head(torch.cat([f_ref, aligned_new - f_ref], dim=1))
        return change_logits, align_fail_logit, theta_delta


def _sobel_edges(img: torch.Tensor) -> torch.Tensor:
    gray = img.mean(dim=1, keepdim=True)
    gx = F.pad(gray[:, :, :, 1:] - gray[:, :, :, :-1], (0, 1, 0, 0))
    gy = F.pad(gray[:, :, 1:, :] - gray[:, :, :-1, :], (0, 0, 0, 1))
    return torch.sqrt(gx * gx + gy * gy + 1e-8)


def _psnr_db(pred: torch.Tensor, target: torch.Tensor) -> float:
    mse = float(F.mse_loss(pred, target).item())
    return round(10.0 * math.log10(1.0 / max(mse, 1e-8)), 2)


@dataclass
class VisionTaskSpec:
    model_id: str
    io_signature: str
    build_wave: str
    priority: int


TASK_SPECS: dict[str, VisionTaskSpec] = {
    "sticker": VisionTaskSpec("symon-sticker", "IMAGE -> PNG", "A / FIRST", 1),
    "upscale": VisionTaskSpec("symon-upscale", "IMAGE -> 2x IMAGE", "B / NEXT", 2),
    "restore": VisionTaskSpec("symon-restore", "IMAGE -> IMAGE", "A / FIRST", 5),
    "read": VisionTaskSpec("symon-read", "IMAGE -> TEXT", "A / FIRST", 6),
    "inspect": VisionTaskSpec("symon-inspect", "IMAGE -> MAP", "B / NEXT", 7),
    "compare": VisionTaskSpec("symon-compare", "2 IMAGES -> MAP", "B / NEXT", 8),
}


def build_model_for_task(task: str, *, width: int = 32) -> nn.Module:
    if task == "restore":
        return NAFStyleRestoreNet(width=width)
    if task == "upscale":
        return ResidualSR2xNet(width=width)
    if task == "sticker":
        return StickerMattingNet(width=width)
    if task == "read":
        return OCRLiteCTCNet(width=width)
    if task == "inspect":
        return PatchAnomalyNet(width=width)
    if task == "compare":
        return SiameseChangeNet(width=width)
    raise ValueError(f"Unsupported vision_cnn task: {task}")


def load_vision_core_safetensors(model: nn.Module, core_path: Path) -> int:
    """Load compatible `SymonVisionStem` weights from a portable `.safetensors` core file."""
    if not core_path.is_file() or not hasattr(model, "core"):
        return 0
    from safetensors.torch import load_file

    src = load_file(str(core_path), device="cpu")
    dst = model.core.state_dict()
    loaded = 0
    matched: dict[str, torch.Tensor] = {}
    for k, target_t in dst.items():
        if k in src and tuple(src[k].shape) == tuple(target_t.shape):
            matched[k] = src[k].to(dtype=target_t.dtype, device=target_t.device)
            loaded += 1
    if matched:
        model.core.load_state_dict(matched, strict=False)
    return loaded


def export_vision_core_safetensors(model: nn.Module, model_dir: Path, source_model_id: str, shared_out: Path | None = None) -> Path:
    """Export `model.core` (`SymonVisionStem`) as a portable BF16 `.safetensors` core checkpoint."""
    from safetensors.torch import save_file

    core_state = {k: v.detach().cpu().to(torch.bfloat16).contiguous() for k, v in model.core.state_dict().items()}
    exp_dir = model_dir / "exports"
    exp_dir.mkdir(parents=True, exist_ok=True)
    local_core = exp_dir / "symon_vision_core.safetensors"
    meta = {"core": "symon_vision_stem", "source_model": source_model_id, "engine": "vision_cnn"}
    save_file(core_state, str(local_core), metadata=meta)
    if shared_out is not None:
        shared_out.parent.mkdir(parents=True, exist_ok=True)
        tmp = shared_out.with_suffix(".safetensors.tmp")
        save_file(core_state, str(tmp), metadata=meta)
        tmp.replace(shared_out)
    return local_core


def compute_task_loss(
    task: str,
    model: nn.Module,
    *,
    split: str = "train",
    seed: int = 0,
    batch_size: int = 4,
    device: torch.device | str = "cpu",
    dataset_name: str = "owned_first_party",
) -> tuple[torch.Tensor, dict[str, float]]:
    if task == "restore":
        b = sample_restore_batch(batch_size, 64, split=split, seed=seed, device=device)
        pred = model(b["noisy"])
        loss = F.l1_loss(pred, b["clean"]) + 0.5 * F.l1_loss(_sobel_edges(pred), _sobel_edges(b["clean"]))
        return loss, {"psnr": _psnr_db(pred.detach(), b["clean"]), "noisy_psnr": _psnr_db(b["noisy"], b["clean"])}

    if task == "upscale":
        b = sample_upscale_batch(batch_size, 64, split=split, seed=seed, device=device)
        pred = model(b["lr"])
        bic = F.interpolate(b["lr"], scale_factor=2, mode="bicubic", align_corners=False)
        loss = F.l1_loss(pred, b["hr"]) + 0.4 * F.l1_loss(_sobel_edges(pred), _sobel_edges(b["hr"]))
        return loss, {"psnr": _psnr_db(pred.detach(), b["hr"]), "bicubic_psnr": _psnr_db(bic, b["hr"])}

    if task == "sticker":
        b = sample_sticker_batch(batch_size, 64, split=split, seed=seed, device=device)
        a_logits, fg_pred = model(b["image"])
        a_pred = torch.sigmoid(a_logits)
        bce = F.binary_cross_entropy_with_logits(a_logits, b["alpha"])
        inter = (a_pred * b["alpha"]).sum(dim=(1, 2, 3))
        union = (a_pred + b["alpha"]).sum(dim=(1, 2, 3)) + 1e-5
        dice = (1.0 - (2.0 * inter / union)).mean()
        fg_loss = F.l1_loss(fg_pred * b["alpha"], b["fg_rgb"] * b["alpha"])
        loss = bce + dice + fg_loss
        iou = float((((a_pred > 0.5) & (b["alpha"] > 0.5)).sum().float() / (((a_pred > 0.5) | (b["alpha"] > 0.5)).sum().float() + 1e-5)).item())
        return loss, {"iou": round(iou, 3)}

    if task == "read":
        b = sample_ocr_batch(batch_size, 32, 128, split=split, seed=seed, device=device)
        logits = model(b["images"])
        log_probs = F.log_softmax(logits, dim=-1).transpose(0, 1)
        in_len = torch.full((logits.size(0),), logits.size(1), dtype=torch.long, device=device)
        loss = F.ctc_loss(log_probs, b["targets"], in_len, b["target_lengths"], blank=0, zero_infinity=True)
        decoded, confs = decode_ctc_greedy(logits.detach())
        exact = sum(1 for p, y in zip(decoded, b["labels"]) if p == y) / max(1, len(decoded))
        return loss, {"exact": round(exact, 3), "conf": round(sum(confs) / max(1, len(confs)), 3)}

    if task == "inspect":
        b = sample_inspect_batch(batch_size, 64, split=split, seed=seed, device=device, dataset_name=dataset_name)
        logits, feat = model(b["images"])
        with torch.no_grad():
            good_mask = (b["has_defect"] < 0.5)
            if good_mask.any():
                center = feat[good_mask].mean(dim=(0, 2, 3), keepdim=True)
                model.normal_center.lerp_(center, 0.1)
        loss = F.binary_cross_entropy_with_logits(logits, b["defect_masks"], pos_weight=torch.tensor([6.0], device=device))
        probs = torch.sigmoid(logits.detach())
        acc = float(((probs.amax(dim=(1, 2, 3)) > 0.5).float() == b["has_defect"]).float().mean().item())
        return loss, {"fixed_thresh_acc": round(acc, 3)}

    if task == "compare":
        b = sample_compare_batch(max(3, batch_size), 64, split=split, seed=seed, device=device)
        chg_logits, align_logit, _ = model(b["ref_images"], b["new_images"])
        seg_loss = F.binary_cross_entropy_with_logits(chg_logits, b["change_masks"], pos_weight=torch.tensor([6.0], device=device))
        align_loss = F.binary_cross_entropy_with_logits(align_logit, b["alignment_failed"])
        loss = seg_loss + 0.5 * align_loss
        align_acc = float(((torch.sigmoid(align_logit.detach()) > 0.5).float() == b["alignment_failed"]).float().mean().item())
        return loss, {"align_acc": round(align_acc, 3)}

    raise ValueError(f"Unsupported task: {task}")


@torch.no_grad()
def evaluate_held_out(
    task: str,
    model: nn.Module,
    *,
    device: torch.device | str = "cpu",
    dataset_name: str = "owned_first_party",
) -> dict[str, Any]:
    model.eval()
    if task == "restore":
        b = sample_restore_batch(8, 64, split="val", seed=777, device=device)
        pred = model(b["noisy"])
        edge_corr = float(F.cosine_similarity(_sobel_edges(pred).flatten(1), _sobel_edges(b["clean"]).flatten(1)).mean().item())
        return {
            "task": task,
            "noisy_psnr_db": _psnr_db(b["noisy"], b["clean"]),
            "denoised_psnr_db": _psnr_db(pred, b["clean"]),
            "edge_digit_preservation": round(edge_corr, 4),
        }

    if task == "upscale":
        b = sample_upscale_batch(8, 64, split="val", seed=778, device=device)
        pred = model(b["lr"])
        bic = F.interpolate(b["lr"], scale_factor=2, mode="bicubic", align_corners=False)
        return {
            "task": task,
            "bicubic_psnr_db": _psnr_db(bic, b["hr"]),
            "sr_2x_psnr_db": _psnr_db(pred, b["hr"]),
            "sr_mae": round(float(F.l1_loss(pred, b["hr"]).item()), 4),
        }

    if task == "sticker":
        b = sample_sticker_batch(8, 64, split="val", seed=779, device=device)
        a_logits, fg_pred = model(b["image"])
        alpha = torch.sigmoid(a_logits)
        rgba = apply_deterministic_outline(fg_pred, alpha, outline_px=2)
        iou = float((((alpha > 0.5) & (b["alpha"] > 0.5)).sum().float() / (((alpha > 0.5) | (b["alpha"] > 0.5)).sum().float() + 1e-5)).item())
        fg_l1 = float(F.l1_loss(fg_pred * b["alpha"], b["fg_rgb"] * b["alpha"]).item())
        return {
            "task": task,
            "thin_structure_holdout_iou": round(iou, 4),
            "fg_color_l1": round(fg_l1, 4),
            "rgba_channels": int(rgba.size(1)),
        }

    if task == "read":
        clean_b = sample_ocr_batch(6, 32, 128, split="val", uncertain=False, seed=780, device=device)
        unc_b = sample_ocr_batch(6, 32, 128, split="val", uncertain=True, seed=781, device=device)
        c_texts, c_confs = decode_ctc_greedy(model(clean_b["images"]))
        u_texts, u_confs = decode_ctc_greedy(model(unc_b["images"]))
        exact = sum(1 for p, y in zip(c_texts, clean_b["labels"]) if p == y) / len(c_texts)
        return {
            "task": task,
            "unseen_template_exact_acc": round(exact, 4),
            "clean_mean_conf": round(sum(c_confs) / len(c_confs), 4),
            "washed_out_mean_conf": round(sum(u_confs) / len(u_confs), 4),
            "uncertain_digits_flagged": all(conf < 0.85 for conf in u_confs),
            "sample_pred": c_texts[:2],
            "sample_ref": clean_b["labels"][:2],
            "sample_uncertain": u_texts[:2],
        }

    if task == "inspect":
        b = sample_inspect_batch(8, 64, split="val", seed=782, device=device, dataset_name=dataset_name)
        logits, _ = model(b["images"])
        preds = (torch.sigmoid(logits).amax(dim=(1, 2, 3)) >= 0.5).float()
        targets = b["has_defect"]
        return {
            "task": task,
            "threshold": 0.5,
            "auto_pass": False,
            "missed_defects": int(((preds == 0) & (targets == 1)).sum().item()),
            "false_rejects": int(((preds == 1) & (targets == 0)).sum().item()),
            "evaluated_parts": int(targets.numel()),
            "mvtec_excluded": True,
        }

    if task == "compare":
        b = sample_compare_batch(9, 64, split="val", seed=783, device=device)
        chg_logits, align_logit, _ = model(b["ref_images"], b["new_images"])
        probs = torch.sigmoid(chg_logits)
        nuisance_idx = (b["change_masks"].amax(dim=(1, 2, 3)) < 0.05) & (b["alignment_failed"] < 0.5)
        nuisance_mean = float(probs[nuisance_idx].mean().item()) if nuisance_idx.any() else 0.0
        align_acc = float(((torch.sigmoid(align_logit) > 0.5).float() == b["alignment_failed"]).float().mean().item())
        return {
            "task": task,
            "nuisance_mean_response": round(nuisance_mean, 4),
            "alignment_failure_acc": round(align_acc, 4),
        }

    raise ValueError(f"Unsupported task: {task}")


def export_vision_model(task: str, model: nn.Module, model_dir: Path, *, export_shared_core: bool = True) -> dict[str, Path]:
    """Export BF16 model weights AND reusable Symon Vision Core `.safetensors`."""
    from safetensors.torch import save_file

    spec = TASK_SPECS[task]
    exp_dir = model_dir / "exports"
    exp_dir.mkdir(parents=True, exist_ok=True)
    out_path = exp_dir / f"{spec.model_id}.safetensors"
    state = {k: v.detach().cpu().to(torch.bfloat16).contiguous() for k, v in model.state_dict().items()}
    save_file(state, str(out_path), metadata={"model_id": spec.model_id, "task": task, "engine": "vision_cnn"})
    local_core = export_vision_core_safetensors(
        model,
        model_dir,
        spec.model_id,
        shared_out=SHARED_CORE_PATH if export_shared_core else None,
    )
    manifest = {
        "model_id": spec.model_id,
        "task": task,
        "engine": "vision_cnn",
        "io_signature": spec.io_signature,
        "build_wave": spec.build_wave,
        "priority": spec.priority,
        "artifact": out_path.name,
        "core_artifact": local_core.name,
        "size_mb": round(out_path.stat().st_size / (1024**2), 3),
        "core_size_mb": round(local_core.stat().st_size / (1024**2), 3),
        "params": sum(p.numel() for p in model.parameters()),
        "core_params": sum(p.numel() for p in model.core.parameters()),
    }
    (exp_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"model": out_path, "core": local_core}


def run_vision_cnn_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Symon Vision CNN Engine with Shared Symon Core (.safetensors)")
    parser.add_argument("--task", choices=tuple(TASK_SPECS.keys()), required=True)
    parser.add_argument("--mode", choices=("check", "smoke", "train", "eval", "export"), default="check")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--width", type=int, default=32)
    parser.add_argument("--lr", type=float, default=5e-4)
    parser.add_argument("--save-every", type=int, default=50)
    parser.add_argument("--eval-every", type=int, default=50)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--dataset-name", default="owned_first_party")
    parser.add_argument("--init-from-core", type=Path, default=None)
    parser.add_argument("--no-publish-shared-core", action="store_true")
    parser.add_argument("--no-bf16", action="store_true")
    parser.add_argument("--no-channels-last", action="store_true")
    parser.add_argument("--compile", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)

    enforce_commercial_dataset_policy(args.dataset_name)
    dev_choice = os.environ.get("SYMON_TRAINING_DEVICE", "auto").lower() if args.device == "auto" else args.device
    device = torch.device("cpu" if dev_choice == "cpu" else ("cuda" if (dev_choice == "cuda" or torch.cuda.is_available()) else "cpu"))
    use_bf16 = device.type == "cuda" and (not args.no_bf16)
    use_channels_last = device.type == "cuda" and (not args.no_channels_last)
    if device.type == "cuda":
        torch.set_float32_matmul_precision("high")

    model = build_model_for_task(args.task, width=args.width).to(device)
    if use_channels_last:
        model = model.to(memory_format=torch.channels_last)
    core_tensors_loaded = 0
    core_src = args.init_from_core
    if core_src is None and args.mode != "check":
        for cand in (SHARED_CORE_PATH, LEGACY_SHARED_CORE_PATH):
            if cand.is_file():
                core_src = cand
                break
    if core_src is not None and Path(core_src).is_file():
        core_tensors_loaded = load_vision_core_safetensors(model, Path(core_src))
    if args.compile and args.mode != "check":
        model = torch.compile(model)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4, fused=(device.type == "cuda"))
    ckpt_dir = args.model_dir / "checkpoints"
    runs_dir = args.model_dir / "runs"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    runs_dir.mkdir(parents=True, exist_ok=True)

    start_step = 0
    best_loss = float("inf")
    latest_ckpt = ckpt_dir / "latest.pt"
    if (args.resume or args.mode in ("eval", "export")) and latest_ckpt.is_file():
        ckpt = torch.load(latest_ckpt, map_location="cpu", weights_only=False)
        if "model_state_dict" in ckpt:
            model.load_state_dict(ckpt["model_state_dict"])
        if args.resume and "optimizer_state_dict" in ckpt:
            opt.load_state_dict(ckpt["optimizer_state_dict"])
            start_step = int(ckpt.get("step", 0))
        best_loss = float(ckpt.get("best_loss", best_loss))

    steps = 2 if args.mode == "check" else (0 if args.mode in ("eval", "export") else max(2, int(args.steps)))
    target_step = start_step + steps
    losses: list[float] = []
    t0 = time.perf_counter()

    for step in range(start_step + 1, target_step + 1):
        model.train()
        opt.zero_grad(set_to_none=True)
        amp_ctx = torch.amp.autocast("cuda", dtype=torch.bfloat16) if use_bf16 else contextlib.nullcontext()
        with amp_ctx:
            loss, metrics = compute_task_loss(
                args.task,
                model,
                split="train",
                seed=step,
                batch_size=max(1, args.batch_size),
                device=device,
                dataset_name=args.dataset_name,
            )
        assert torch.isfinite(loss), f"Non-finite loss at step {step}"
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()

        lval = round(float(loss.item()), 4)
        losses.append(lval)
        best_loss = min(best_loss, lval)

        if step == start_step + 1 or step == target_step or step % max(1, min(10, args.eval_every)) == 0:
            extras = " ".join(f"{k}={v}" for k, v in metrics.items())
            vram = (
                f"VRAM {torch.cuda.max_memory_allocated() / (1024**3):.2f} GB"
                if device.type == "cuda"
                else f"device={device.type}"
            )
            print(
                f"step {step:4d}/{target_step} | loss {lval:.4f} | lr {args.lr:.2e} | {extras} | core_loaded={core_tensors_loaded} | {vram}",
                flush=True,
            )

        if args.mode != "check" and (step % max(1, args.save_every) == 0 or step == target_step):
            raw_m = getattr(model, "_orig_mod", model)
            meta_cfg = asdict(TASK_SPECS[args.task]) | {"width": args.width}
            torch.save(
                {
                    "engine": "vision_cnn",
                    "task": args.task,
                    "step": step,
                    "best_loss": best_loss,
                    "core_tensors_loaded": core_tensors_loaded,
                    "model_config": meta_cfg,
                    "model_state_dict": raw_m.state_dict(),
                    "optimizer_state_dict": opt.state_dict(),
                },
                latest_ckpt,
            )
            torch.save(
                {
                    "engine": "vision_cnn",
                    "task": args.task,
                    "step": step,
                    "best_loss": best_loss,
                    "model_config": meta_cfg,
                    "model_state_dict": {k: v.detach().cpu().to(torch.bfloat16) for k, v in raw_m.state_dict().items()},
                },
                ckpt_dir / "best.pt",
            )

    raw_m = getattr(model, "_orig_mod", model)
    held_out = evaluate_held_out(args.task, raw_m, device=device, dataset_name=args.dataset_name)
    if args.mode in ("smoke", "train", "eval"):
        (runs_dir / "held_out_eval.json").write_text(json.dumps(held_out, indent=2) + "\n", encoding="utf-8")

    exports = None
    if args.mode in ("smoke", "train", "export"):
        exports = export_vision_model(
            args.task,
            raw_m,
            args.model_dir,
            export_shared_core=(not args.no_publish_shared_core),
        )

    result = {
        "engine": "vision_cnn",
        "task": args.task,
        "model_id": TASK_SPECS[args.task].model_id,
        "mode": args.mode,
        "steps_run": steps,
        "final_step": target_step,
        "params": sum(p.numel() for p in raw_m.parameters()),
        "core_params": sum(p.numel() for p in raw_m.core.parameters()),
        "core_tensors_loaded": core_tensors_loaded,
        "loss_start": losses[0] if losses else None,
        "loss_end": losses[-1] if losses else None,
        "held_out": held_out,
        "export_path": str(exports["model"]) if exports else None,
        "core_export_path": str(exports["core"]) if exports else None,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "device": str(device),
    }
    if args.mode != "check":
        (ckpt_dir / "run_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"[vision_cnn:{args.task}] OK params={result['params']} core_loaded={core_tensors_loaded} held_out={json.dumps(held_out)}", flush=True)
    return result


if __name__ == "__main__":
    run_vision_cnn_cli()
