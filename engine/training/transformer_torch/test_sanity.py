"""
Step 2 Automated Sanity & Regression Test Suite
================================================
Catches the exact bugs that waste GPU hours BEFORE launching long runs:
  1. Tied embeddings       — verifies token_emb & lm_head share 1 tensor before & after save/load
  2. KV-cache equivalence  — verifies prefill + step-by-step cached decode == full parallel forward
  3. Checkpoint resume     — verifies per-block compile + clean_state_dict() + AdamW resume round-trip
  4. Data-shard integrity  — verifies train.bin/val.bin uint16 alignment, meta.json counts & vocab bounds
  5. Saved 322M smoke load — verifies fineweb_322m/best.pt (if present) loads cleanly with finite logits

Usage:
  python step2/test_sanity.py
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np
import torch

import sys
from pathlib import Path as _Path

_REPO_ROOT = str(_Path(__file__).resolve().parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from config_322m import ModelConfig, TrainConfig
from transformer_322m import ModernTransformerLM
from train_bin import (
    load_weights_only,
    restore_rng_state,
    save_best_inference_checkpoint,
    save_latest_checkpoint,
)


def make_tiny_cfg() -> ModelConfig:
    return ModelConfig(
        vocab_size=256,
        context_len=64,
        d_model=64,
        n_layers=2,
        n_heads=4,
        n_kv_heads=2,
        d_ff=128,
        use_grad_checkpoint=False,
    )


def test_tied_embeddings(device: torch.device) -> None:
    """Verify token_emb and lm_head share the exact same underlying storage before & after reload."""
    cfg = make_tiny_cfg()
    model = ModernTransformerLM(cfg).to(device)
    assert model.lm_head.weight is model.token_emb.weight, "Weights are not tied!"
    assert model.lm_head.weight.data_ptr() == model.token_emb.weight.data_ptr()

    with tempfile.TemporaryDirectory() as tmp:
        ckpt_path = Path(tmp) / "best.pt"
        save_best_inference_checkpoint(ckpt_path, model, cfg, step=1, val_loss=1.23, tokens_seen=100)
        ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
        reloaded = ModernTransformerLM(ModelConfig.from_dict(ckpt["model_config"])).to(dtype=torch.bfloat16)
        reloaded.load_state_dict(ckpt["model_state_dict"])
        reloaded = reloaded.to(device)
        assert reloaded.lm_head.weight is reloaded.token_emb.weight, "Reload broke weight tying!"
        assert reloaded.lm_head.weight.data_ptr() == reloaded.token_emb.weight.data_ptr()
    print("[PASS] 1. Tied embeddings (shared data_ptr before & after save/reload)")


@torch.no_grad()
def test_kv_cache_equivalence(device: torch.device) -> None:
    """
    Verify prefill + token-by-token KV-cache decoding matches full parallel forward pass.
    (Catches prefill cache bugs, RoPE start_pos offset bugs, and causal-mask mistakes!)
    """
    torch.manual_seed(0)
    cfg = make_tiny_cfg()
    model = ModernTransformerLM(cfg).to(device).eval()

    B, T_prompt, T_decode = 2, 6, 10
    T_total = T_prompt + T_decode
    ids = torch.randint(0, cfg.vocab_size, (B, T_total), device=device)

    # Full parallel reference pass (no KV-cache)
    full_logits, _, _ = model(ids, targets=None, kv_caches=None, start_pos=0)

    # Prefill + step-by-step KV-cache decode
    kv_caches = [None] * cfg.n_layers
    prefill_logits, _, kv_caches = model(ids[:, :T_prompt], targets=None, kv_caches=kv_caches, start_pos=0)
    assert kv_caches is not None and len(kv_caches) == cfg.n_layers, "Prefill failed to populate KV-cache!"

    pieces = [prefill_logits]
    for step_idx in range(T_decode):
        pos = T_prompt + step_idx
        tok = ids[:, pos : pos + 1]
        step_logits, _, kv_caches = model(tok, targets=None, kv_caches=kv_caches, start_pos=pos)
        pieces.append(step_logits)

    cached_logits = torch.cat(pieces, dim=1)
    head_dim = cfg.d_model // cfg.n_heads
    assert kv_caches[0][0].shape == (B, cfg.n_kv_heads, T_total, head_dim), (
        f"Unexpected KV-cache shape: {kv_caches[0][0].shape}"
    )

    max_diff = (full_logits - cached_logits).abs().max().item()
    assert max_diff < 1e-4, f"KV-cache logits drifted from full forward! max_diff={max_diff:.6f}"
    print(f"[PASS] 2. KV-cache numerical equivalence (max_abs_diff = {max_diff:.2e} < 1e-4)")


def test_checkpoint_resume_roundtrip(device: torch.device) -> None:
    """Verify per-block compile -> clean_state_dict() -> full AdamW resume works cleanly."""
    torch.manual_seed(1)
    cfg = make_tiny_cfg()
    tcfg = TrainConfig(micro_batch_size=2, grad_accum_steps=1, ce_chunk_size=16)

    model = ModernTransformerLM(cfg).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, fused=(device.type == "cuda"))
    if device.type == "cuda":
        model.compile_blocks()

    x = torch.randint(0, cfg.vocab_size, (2, 32), device=device)
    y = torch.randint(0, cfg.vocab_size, (2, 32), device=device)

    for _ in range(2):
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            _, loss, _ = model(x, y, ce_chunk_size=16)
        loss.backward()
        optimizer.step()

    with tempfile.TemporaryDirectory() as tmp:
        latest_path = Path(tmp) / "latest.pt"
        save_latest_checkpoint(latest_path, model, optimizer, cfg, tcfg, step=2, best_val_loss=4.5, tokens_seen=128)
        ckpt = torch.load(latest_path, map_location="cpu", weights_only=False)

        bad_keys = [k for k in ckpt["model_state_dict"] if "_orig_mod" in k]
        assert not bad_keys, f"Found unstripped torch.compile keys: {bad_keys[:3]}"

        resumed = ModernTransformerLM(ModelConfig.from_dict(ckpt["model_config"])).to(device)
        resumed.load_state_dict(ckpt["model_state_dict"])
        resumed_opt = torch.optim.AdamW(resumed.parameters(), lr=1e-3, fused=(device.type == "cuda"))
        resumed_opt.load_state_dict(ckpt["optimizer_state_dict"])

        # Verify exact weight equality
        orig_clean = model.clean_state_dict()
        for k, v in resumed.state_dict().items():
            diff = (v - orig_clean[k]).abs().max().item()
            assert diff == 0.0, f"Weight mismatch on {k}: {diff}"

        # Run 1 resumed training step to verify optimizer states work smoothly on device
        resumed_opt.zero_grad(set_to_none=True)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            _, loss2, _ = resumed(x, y, ce_chunk_size=16)
        loss2.backward()
        resumed_opt.step()
        assert torch.isfinite(loss2).item(), "Resumed step produced non-finite loss!"

    print("[PASS] 3. Checkpoint save & AdamW resume round-trip (0 _orig_mod keys, exact weights)")


def test_data_shards() -> None:
    """Verify prepared dataset dirs have intact uint16 shards matching meta.json."""
    training_root = Path(__file__).resolve().parents[3] / "training"
    m322 = training_root / "symon-322m-instruct"
    if not m322.exists():
        print("[SKIP] 4. Data shards (symon-322m-instruct/ not found)")
        return

    checked = 0
    candidate_dirs = [
        m322 / "pretrain" / "data",
        m322 / "labs" / "tinystories" / "data",
    ]
    for ds_dir in [d for d in candidate_dirs if d.is_dir()]:
        meta_path = ds_dir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        vocab_limit = int(meta.get("vocab_size", 50257))

        for split_name, meta_key in [("train.bin", "train_tokens"), ("val.bin", "val_tokens")]:
            shard = ds_dir / split_name
            if not shard.exists():
                continue
            size_bytes = shard.stat().st_size
            assert size_bytes > 0 and size_bytes % 2 == 0, f"Corrupt uint16 size in {shard}: {size_bytes}"
            mm = np.memmap(shard, dtype=np.uint16, mode="r")
            if meta_key in meta:
                assert len(mm) == meta[meta_key], f"{shard}: len {len(mm)} != meta {meta[meta_key]}"
            # Check start, middle, and end windows for out-of-range token IDs
            n = len(mm)
            for offset in [0, max(0, n // 2 - 50_000), max(0, n - 100_000)]:
                window = mm[offset : offset + 100_000]
                max_id = int(window.max())
                assert max_id < vocab_limit, f"{shard}: token ID {max_id} >= vocab {vocab_limit}"
            checked += 1

    if checked == 0:
        print("[SKIP] 4. Data shards (no .bin shards prepared yet — run `make prep-all`)")
        return
    print(f"[PASS] 4. Data-shard integrity ({checked} uint16 .bin shards verified against meta.json)")


@torch.no_grad()
def test_saved_322m_checkpoint(device: torch.device) -> None:
    """Smoke-load the real symon-322m-instruct pretrain/best.pt checkpoint if present and verify finite logits."""
    ckpt_path = Path(__file__).resolve().parents[3] / "training" / "symon-322m-instruct" / "pretrain" / "checkpoints" / "best.pt"
    if not ckpt_path.exists():
        print("[SKIP] 5. Saved 322M checkpoint (symon-322m-instruct/pretrain/checkpoints/best.pt not found)")
        return

    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    mcfg.use_grad_checkpoint = False
    model = ModernTransformerLM(mcfg).to(dtype=torch.bfloat16)
    model.load_state_dict(ckpt["model_state_dict"])
    model = model.to(device).eval()

    assert model.lm_head.weight is model.token_emb.weight
    sample_ids = torch.tensor([[464, 1738, 262, 6766, 3073]], dtype=torch.long, device=device)
    with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
        logits, _, _ = model(sample_ids)
    assert torch.isfinite(logits).all().item(), "Non-finite logits from fineweb_322m/best.pt!"
    step = ckpt.get("step", "?")
    vloss = ckpt.get("val_loss", "?")
    del model, logits, ckpt
    if device.type == "cuda":
        torch.cuda.empty_cache()
    print(f"[PASS] 5. Saved fineweb_322m/best.pt smoke load (step={step}, val_loss={vloss:.4f}, finite logits)")


def test_init_from_and_rng_reproducibility(device: torch.device) -> None:
    """Verify --init-from weight loading (with RoPE/context override) & exact RNG checkpointing."""
    torch.manual_seed(123)
    np.random.seed(123)
    cfg = make_tiny_cfg()
    tcfg = TrainConfig(micro_batch_size=2, grad_accum_steps=1, ce_chunk_size=16)

    model = ModernTransformerLM(cfg).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, fused=(device.type == "cuda"))

    with tempfile.TemporaryDirectory() as tmp:
        latest_path = Path(tmp) / "latest.pt"
        best_path = Path(tmp) / "best.pt"
        save_latest_checkpoint(latest_path, model, optimizer, cfg, tcfg, step=5, best_val_loss=3.21, tokens_seen=512)
        expected_np = np.random.randint(0, 10_000, size=(8,))
        expected_torch = torch.randn(4, device=device)

        ckpt = torch.load(latest_path, map_location="cpu", weights_only=False)
        assert "rng_state" in ckpt, "latest.pt missing rng_state!"
        assert restore_rng_state(ckpt["rng_state"]) is True
        actual_np = np.random.randint(0, 10_000, size=(8,))
        actual_torch = torch.randn(4, device=device)
        assert np.array_equal(expected_np, actual_np), "NumPy RNG state did not reproduce identically!"
        assert torch.equal(expected_torch, actual_torch), "Torch/CUDA RNG state did not reproduce identically!"

        # Verify weights-only --init-from with extended context_len & rope_theta override
        save_best_inference_checkpoint(best_path, model, cfg, step=5, val_loss=3.21, tokens_seen=512)
        new_cfg, clean_sd, _ = load_weights_only(best_path, context_len=128, rope_theta=100_000.0, grad_ckpt=False)
        assert new_cfg.context_len == 128 and new_cfg.rope_theta == 100_000.0
        extended = ModernTransformerLM(new_cfg).to(device)
        extended.load_state_dict(clean_sd)
        assert extended.lm_head.weight is extended.token_emb.weight
        long_x = torch.randint(0, new_cfg.vocab_size, (1, 100), device=device)
        with torch.no_grad():
            logits, _, _ = extended(long_x)
        assert logits.shape == (1, 100, new_cfg.vocab_size) and torch.isfinite(logits).all().item()

    print("[PASS] 6. --init-from RoPE/context extension & exact RNG checkpoint reproducibility")


def main() -> None:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("=" * 72)
    print(f"SYMONMODELTRAINING SANITY & REGRESSION TESTS (device={device})")
    print("=" * 72)
    test_tied_embeddings(device)
    test_kv_cache_equivalence(device)
    test_checkpoint_resume_roundtrip(device)
    test_data_shards()
    test_saved_322m_checkpoint(device)
    test_init_from_and_rng_reproducibility(device)
    print("=" * 72)
    print("ALL TESTS PASSED!")
    print("=" * 72)


if __name__ == "__main__":
    main()
