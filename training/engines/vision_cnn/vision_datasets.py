"""
training/engines/vision_cnn/vision_datasets.py
================================================
First-party owned synthetic dataset generators and commercial provenance guards
for all 6 `vision_cnn` models:
  - `restore`  : clean object crops paired with synthetic camera blur & noise (split by physical object_id)
  - `upscale`  : HR crops paired with 2x downsampled + compressed LR inputs
  - `sticker`  : foreground subjects + thin-structure holdouts (hair/cables/clutter) with soft alpha mattes
  - `read`     : synthetic nameplate crops with glare, rotation & wear + unseen label holdouts
  - `inspect`  : owned good/defective parts split by part_id & batch_id (blocks MVTec benchmark paths!)
  - `compare`  : paired reference/view frames with real deltas, lighting nuisances, and failed alignment cases

All generators depend strictly on Pillow + NumPy + PyTorch (no GPL dependencies, no external downloads).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw, ImageFilter

OCR_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-"
OCR_VOCAB_SIZE = len(OCR_CHARS) + 1  # index 0 reserved for CTC blank
OCR_CHAR_TO_IDX = {ch: idx + 1 for idx, ch in enumerate(OCR_CHARS)}
OCR_IDX_TO_CHAR = {idx + 1: ch for idx, ch in enumerate(OCR_CHARS)}

FORBIDDEN_COMMERCIAL_DATASETS = ("mvtec", "mvtec_ad", "mvtec-ad")


def enforce_commercial_dataset_policy(dataset_name: str | None) -> None:
    """Block prohibited non-commercial benchmark datasets such as MVTec (REV 03)."""
    val = str(dataset_name or "").strip().lower()
    if not val:
        return
    for bad in FORBIDDEN_COMMERCIAL_DATASETS:
        if bad in val:
            raise ValueError(
                f"Commercial policy block: dataset '{dataset_name}' matches forbidden benchmark '{bad}'. "
                "Symon REV 03 requires owned/first-party images only."
            )


def _pil_to_tensor(img: Image.Image) -> torch.Tensor:
    arr = np.asarray(img, dtype=np.float32) / 255.0
    if arr.ndim == 2:
        return torch.from_numpy(arr).unsqueeze(0)
    return torch.from_numpy(arr).permute(2, 0, 1).contiguous()


def _make_base_object_image(
    obj_id: int,
    size: int = 64,
    *,
    defect: bool = False,
    seed_offset: int = 0,
) -> tuple[Image.Image, np.ndarray]:
    rng = np.random.default_rng(obj_id * 997 + seed_offset + 17)
    bg_color = tuple(int(c) for c in rng.integers(32, 85, size=3))
    fg_color = tuple(int(c) for c in rng.integers(145, 240, size=3))
    accent = tuple(int(c) for c in rng.integers(90, 235, size=3))

    img = Image.new("RGB", (size, size), bg_color)
    draw = ImageDraw.Draw(img)
    margin = max(6, size // 8)
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=max(3, size // 12),
        fill=fg_color,
        outline=accent,
        width=2,
    )
    # Crisp printed digits / serial notch so restoration & SR test digit fidelity
    label = f"{(obj_id % 90) + 10:02d}"
    draw.text((size // 3, size // 3), label, fill=(20, 24, 30))

    defect_mask = np.zeros((size, size), dtype=np.float32)
    if defect:
        x0 = int(rng.integers(margin + 4, max(margin + 5, size - margin - 10)))
        y0 = int(rng.integers(margin + 4, max(margin + 5, size - margin - 10)))
        x1 = min(size - margin - 2, x0 + int(rng.integers(6, max(7, size // 5))))
        y1 = min(size - margin - 2, y0 + int(rng.integers(4, max(5, size // 6))))
        draw.line([(x0, y0), (x1, y1)], fill=(230, 48, 48), width=2)
        draw_m = Image.new("L", (size, size), 0)
        ImageDraw.Draw(draw_m).line([(x0, y0), (x1, y1)], fill=255, width=3)
        defect_mask = np.asarray(draw_m, dtype=np.float32) / 255.0
    return img, defect_mask


def sample_restore_batch(
    batch_size: int = 4,
    size: int = 64,
    *,
    split: str = "train",
    seed: int = 0,
    device: torch.device | str = "cpu",
) -> dict[str, torch.Tensor]:
    """Generate clean + sensor-noised/blurred images split strictly by physical object_id."""
    rng = np.random.default_rng(seed + (10_000 if split == "val" else 0))
    id_range = (0, 24) if split == "train" else (100, 116)
    noisy_list, clean_list, edge_list = [], [], []

    for i in range(batch_size):
        obj_id = int(rng.integers(id_range[0], id_range[1]))
        clean_pil, defect_mask = _make_base_object_image(obj_id, size=size, defect=(i % 2 == 1), seed_offset=i)
        blurred = clean_pil.filter(ImageFilter.GaussianBlur(radius=float(rng.uniform(0.35, 0.95))))
        clean_t = _pil_to_tensor(clean_pil)
        noisy_t = (_pil_to_tensor(blurred) + torch.from_numpy(
            rng.normal(0.0, float(rng.uniform(0.05, 0.12)), size=(3, size, size)).astype(np.float32)
        )).clamp(0.0, 1.0)
        noisy_list.append(noisy_t)
        clean_list.append(clean_t)
        edge_list.append(torch.from_numpy(defect_mask).unsqueeze(0))

    return {
        "noisy": torch.stack(noisy_list).to(device),
        "clean": torch.stack(clean_list).to(device),
        "defect_mask": torch.stack(edge_list).to(device),
    }


def sample_upscale_batch(
    batch_size: int = 4,
    hr_size: int = 64,
    *,
    split: str = "train",
    seed: int = 0,
    device: torch.device | str = "cpu",
) -> dict[str, torch.Tensor]:
    """Generate paired high-resolution and 2x degraded low-resolution inputs."""
    rng = np.random.default_rng(seed + (20_000 if split == "val" else 0))
    id_range = (0, 24) if split == "train" else (200, 216)
    lr_size = hr_size // 2
    lr_list, hr_list = [], []

    for i in range(batch_size):
        obj_id = int(rng.integers(id_range[0], id_range[1]))
        hr_pil, _ = _make_base_object_image(obj_id, size=hr_size, defect=(i % 3 == 0), seed_offset=i)
        opt_blur = hr_pil.filter(ImageFilter.GaussianBlur(radius=float(rng.uniform(0.4, 0.85))))
        lr_pil = opt_blur.resize((lr_size, lr_size), resample=Image.Resampling.BICUBIC)
        lr_t = (_pil_to_tensor(lr_pil) + torch.from_numpy(
            rng.normal(0.0, 0.015, size=(3, lr_size, lr_size)).astype(np.float32)
        )).clamp(0.0, 1.0)
        hr_t = _pil_to_tensor(hr_pil)
        lr_list.append(lr_t)
        hr_list.append(hr_t)

    return {
        "lr": torch.stack(lr_list).to(device),
        "hr": torch.stack(hr_list).to(device),
    }


def sample_sticker_batch(
    batch_size: int = 4,
    size: int = 64,
    *,
    split: str = "train",
    seed: int = 0,
    device: torch.device | str = "cpu",
) -> dict[str, torch.Tensor]:
    """Generate foreground cutout pairs; val split explicitly adds thin strands/cables/clutter."""
    rng = np.random.default_rng(seed + (30_000 if split == "val" else 0))
    comp_list, fg_list, alpha_list = [], [], []

    for _ in range(batch_size):
        bg = Image.new("RGB", (size, size), tuple(int(c) for c in rng.integers(25, 110, size=3)))
        fg = Image.new("RGB", (size, size), (0, 0, 0))
        alpha = Image.new("L", (size, size), 0)
        draw_fg = ImageDraw.Draw(fg)
        draw_al = ImageDraw.Draw(alpha)

        fg_col = tuple(int(c) for c in rng.integers(140, 248, size=3))
        x0, y0 = int(rng.integers(size // 5, size // 3)), int(rng.integers(size // 5, size // 3))
        x1, y1 = int(rng.integers(size * 2 // 3, size - size // 7)), int(rng.integers(size * 2 // 3, size - size // 7))
        draw_fg.ellipse([x0, y0, x1, y1], fill=fg_col)
        draw_al.ellipse([x0, y0, x1, y1], fill=255)

        if split == "val":
            # Thin held-out strands/cables protruding past primary silhouette
            cable_col = tuple(int(c) for c in rng.integers(170, 250, size=3))
            cx, cy = (x0 + x1) // 2, y0 + 2
            draw_fg.line([(cx, cy), (cx - 10, max(2, y0 - 10))], fill=cable_col, width=2)
            draw_al.line([(cx, cy), (cx - 10, max(2, y0 - 10))], fill=220, width=2)
            draw_fg.line([(cx + 4, cy), (cx + 12, max(2, y0 - 8))], fill=cable_col, width=1)
            draw_al.line([(cx + 4, cy), (cx + 12, max(2, y0 - 8))], fill=200, width=1)

        soft_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=0.6))
        a_np = np.asarray(soft_alpha, dtype=np.float32) / 255.0
        fg_np = np.asarray(fg, dtype=np.float32) / 255.0
        bg_np = np.asarray(bg, dtype=np.float32) / 255.0
        comp_np = fg_np * a_np[:, :, None] + bg_np * (1.0 - a_np[:, :, None])

        comp_list.append(torch.from_numpy(comp_np).permute(2, 0, 1).contiguous())
        fg_list.append(torch.from_numpy(fg_np).permute(2, 0, 1).contiguous())
        alpha_list.append(torch.from_numpy(a_np).unsqueeze(0).contiguous())

    return {
        "image": torch.stack(comp_list).to(device),
        "fg_rgb": torch.stack(fg_list).to(device),
        "alpha": torch.stack(alpha_list).to(device),
    }


def encode_ocr_text(text: str) -> list[int]:
    return [OCR_CHAR_TO_IDX[ch] for ch in text if ch in OCR_CHAR_TO_IDX]


def decode_ctc_greedy(logits: torch.Tensor) -> tuple[list[str], list[float]]:
    """Decode [B, T, V] logits via CTC greedy collapse + mean non-blank token confidence."""
    probs = F.softmax(logits, dim=-1)
    best_probs, best_ids = probs.max(dim=-1)  # [B, T]
    texts: list[str] = []
    confs: list[float] = []
    for b in range(best_ids.size(0)):
        prev = 0
        chars: list[str] = []
        tok_confs: list[float] = []
        for t in range(best_ids.size(1)):
            idx = int(best_ids[b, t].item())
            p = float(best_probs[b, t].item())
            if idx != 0 and idx != prev:
                chars.append(OCR_IDX_TO_CHAR.get(idx, "?"))
                tok_confs.append(p)
            prev = idx
        texts.append("".join(chars))
        confs.append(round(sum(tok_confs) / len(tok_confs), 4) if tok_confs else 0.0)
    return texts, confs


def sample_ocr_batch(
    batch_size: int = 4,
    height: int = 32,
    width: int = 128,
    *,
    split: str = "train",
    uncertain: bool = False,
    seed: int = 0,
    device: torch.device | str = "cpu",
) -> dict[str, Any]:
    """Render owned nameplate crops with glare/rotation/wear; holds out unseen templates in val."""
    rng = np.random.default_rng(seed + (40_000 if split == "val" else 0) + (500 if uncertain else 0))
    prefix_pool = ("SN", "AX", "M4") if split == "train" else ("RV", "PT", "QA")
    imgs: list[torch.Tensor] = []
    labels: list[str] = []
    targets: list[int] = []
    target_lengths: list[int] = []

    for _ in range(batch_size):
        pfx = prefix_pool[int(rng.integers(0, len(prefix_pool)))]
        digits = "".join(str(int(rng.integers(0, 10))) for _ in range(3))
        text = f"{pfx}-{digits}"
        bg = int(rng.integers(205, 245)) if split == "train" else int(rng.integers(180, 225))
        img = Image.new("RGB", (width, height), (bg, bg, bg - 4))
        draw = ImageDraw.Draw(img)
        draw.rectangle([2, 2, width - 3, height - 3], outline=(40, 44, 52), width=1)
        draw.text((12, max(6, height // 3)), text, fill=(18, 22, 28))

        angle = float(rng.uniform(-4.5, 4.5))
        img = img.rotate(angle, fillcolor=(bg, bg, bg - 4))

        # Synthetic specular glare patch
        arr = np.asarray(img, dtype=np.float32) / 255.0
        gx = int(rng.integers(10, width - 28))
        arr[:, gx : gx + 14, :] = np.clip(arr[:, gx : gx + 14, :] + 0.14, 0.0, 1.0)
        if uncertain:
            # Heavy sensor blur/glare washout so confident model must flag uncertainty
            arr[:, :, :] = np.clip(arr * 0.15 + 0.82 + rng.normal(0.0, 0.08, size=arr.shape), 0.0, 1.0)
        imgs.append(torch.from_numpy(arr.astype(np.float32)).permute(2, 0, 1).contiguous())
        labels.append(text)
        ids = encode_ocr_text(text)
        targets.extend(ids)
        target_lengths.append(len(ids))

    return {
        "images": torch.stack(imgs).to(device),
        "labels": labels,
        "targets": torch.tensor(targets, dtype=torch.long, device=device),
        "target_lengths": torch.tensor(target_lengths, dtype=torch.long, device=device),
    }


def sample_inspect_batch(
    batch_size: int = 4,
    size: int = 64,
    *,
    split: str = "train",
    seed: int = 0,
    device: torch.device | str = "cpu",
    dataset_name: str = "owned_first_party_parts",
) -> dict[str, torch.Tensor]:
    """Generate normal/defective part crops split by part_id & batch_id (MVTec explicitly blocked)."""
    enforce_commercial_dataset_policy(dataset_name)
    rng = np.random.default_rng(seed + (50_000 if split == "val" else 0))
    batch_offset = 0 if split == "train" else 500
    imgs, masks, has_defects = [], [], []

    for i in range(batch_size):
        is_def = (i % 2 == 1)
        part_id = (batch_offset + int(rng.integers(0, 16)))
        pil, dmask = _make_base_object_image(part_id, size=size, defect=is_def, seed_offset=i)
        imgs.append(_pil_to_tensor(pil))
        masks.append(torch.from_numpy(dmask).unsqueeze(0))
        has_defects.append(1.0 if is_def else 0.0)

    return {
        "images": torch.stack(imgs).to(device),
        "defect_masks": torch.stack(masks).to(device),
        "has_defect": torch.tensor(has_defects, dtype=torch.float32, device=device),
    }


def sample_compare_batch(
    batch_size: int = 4,
    size: int = 64,
    *,
    split: str = "train",
    seed: int = 0,
    device: torch.device | str = "cpu",
) -> dict[str, torch.Tensor]:
    """Generate paired before/after images: changed parts, lighting-only nuisances, and failed alignment."""
    rng = np.random.default_rng(seed + (60_000 if split == "val" else 0))
    refs, views, change_masks, align_failed = [], [], [], []

    for i in range(batch_size):
        part_id = int(rng.integers(0, 24)) + (1000 if split == "val" else 0)
        ref_pil, _ = _make_base_object_image(part_id, size=size, defect=False, seed_offset=i)
        mode = i % 3  # 0=no-change lighting nuisance, 1=real local change + drift, 2=severe misalignment
        ref_t = _pil_to_tensor(ref_pil)

        if mode == 1:
            changed_pil, dmask = _make_base_object_image(part_id, size=size, defect=True, seed_offset=i)
            view_t = _pil_to_tensor(changed_pil)
            # Minor camera shift (1-2 px) + lighting change nuisance
            shift_x, shift_y = int(rng.choice([-1, 1])), int(rng.choice([-1, 1]))
            view_t = torch.roll(view_t, shifts=(shift_y, shift_x), dims=(1, 2))
            mask_t = torch.roll(torch.from_numpy(dmask).unsqueeze(0), shifts=(shift_y, shift_x), dims=(1, 2))
            gain = float(rng.uniform(0.85, 1.15))
            view_t = (view_t * gain).clamp(0.0, 1.0)
            bad_align = 0.0
        elif mode == 2:
            # Severe misalignment / out-of-frame tilt
            rot = ref_pil.rotate(float(rng.choice([-24.0, 24.0])), fillcolor=(20, 20, 24))
            view_t = _pil_to_tensor(rot)
            mask_t = torch.zeros((1, size, size), dtype=torch.float32)
            bad_align = 1.0
        else:
            # Lighting drift only, zero structural change
            gain = float(rng.uniform(0.75, 1.25))
            bias = float(rng.uniform(-0.08, 0.08))
            view_t = (ref_t * gain + bias).clamp(0.0, 1.0)
            mask_t = torch.zeros((1, size, size), dtype=torch.float32)
            bad_align = 0.0

        refs.append(ref_t)
        views.append(view_t)
        change_masks.append(mask_t)
        align_failed.append(bad_align)

    return {
        "ref_images": torch.stack(refs).to(device),
        "new_images": torch.stack(views).to(device),
        "change_masks": torch.stack(change_masks).to(device),
        "alignment_failed": torch.tensor(align_failed, dtype=torch.float32, device=device),
    }
