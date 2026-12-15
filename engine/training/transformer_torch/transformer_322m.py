"""
Step 2B: Modern ~322M Decoder-Only Transformer + <15 GB VRAM Preflight Guard
============================================================================
Upgrades every single block from Step 1 to modern RoPE + GQA + SwiGLU internals:
  1. RoPE (Rotary Position Embeddings)  — rotates Q & K instead of adding learned pos_emb
  2. GQA (Grouped-Query Attention)      — 16 Q heads share 4 KV heads (4x smaller KV cache!)
  3. QK-Norm                            — RMSNorm on Q & K per head prevents attention spikes
  4. SwiGLU MLP                         — 3-matrix gated feed-forward (better loss/param)
  5. Activation Checkpointing           — recomputes block activations during backward (3-5x less VRAM)
  6. Checkpointed Chunked Cross-Entropy — avoids materializing a giant (B, T, 50304) FP32 logits spike
  7. Built-in KV-Cache                  — fast O(1)-per-step autoregressive generation for Step 2D

Run this file directly to execute a 2-step VRAM Preflight Benchmark on your RTX 5070 Ti:
  python step2/model.py --micro-batch 8
"""

from __future__ import annotations

import argparse
import math
import os
import time

# Silence Triton 3.9's noisy FP-fusion deprecation warning & cut CUDA allocator fragmentation
os.environ.setdefault("TRITON_DEFAULT_FP_FUSION", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

if __package__:
    from .config_322m import ModelConfig, TrainConfig
else:
    import sys
    from pathlib import Path as _Path

    _REPO_ROOT = str(_Path(__file__).resolve().parent)
    if _REPO_ROOT not in sys.path:
        sys.path.insert(0, _REPO_ROOT)
    from config_322m import ModelConfig, TrainConfig


# =============================================================================
# ROTARY POSITION EMBEDDINGS (RoPE)
# =============================================================================
def precompute_rope_freqs(
    head_dim: int, max_seq_len: int, theta: float = 10_000.0
) -> tuple[torch.Tensor, torch.Tensor]:
    """
    Precompute real-valued cos/sin rotation tables for RoPE (no complex tensors,
    so torch.compile + BF16 stay fast and clean).
    Output shapes: (1, 1, max_seq_len, head_dim // 2).
    """
    half_dim = head_dim // 2
    inv_freq = 1.0 / (theta ** (torch.arange(0, half_dim, dtype=torch.float32) / half_dim))
    positions = torch.arange(max_seq_len, dtype=torch.float32)
    angles = torch.outer(positions, inv_freq)  # (max_seq_len, half_dim)
    cos = angles.cos()[None, None, :, :]       # (1, 1, max_seq_len, half_dim)
    sin = angles.sin()[None, None, :, :]
    return cos, sin


def apply_rope(x: torch.Tensor, cos: torch.Tensor, sin: torch.Tensor) -> torch.Tensor:
    """
    Rotate pairs of features in Q or K by position-dependent angles so dot products
    naturally encode relative distance (token_i - token_j).
    """
    x1, x2 = x.float().chunk(2, dim=-1)
    rotated = torch.cat([x1 * cos - x2 * sin, x2 * cos + x1 * sin], dim=-1)
    return rotated.to(x.dtype)


# =============================================================================
# MODERN TRANSFORMER BLOCKS (GQA + QK-Norm + RoPE + SwiGLU)
# =============================================================================
class GroupedQueryAttention(nn.Module):
    """
    Grouped-Query Attention (GQA):
      - Projects input into n_heads Queries (16) and fewer n_kv_heads Keys/Values (4).
      - Every group of 4 Query heads shares 1 Key/Value head, shrinking KV-cache 4x.
      - Uses PyTorch's native fused Flash/SDPA kernel with enable_gqa=True.
    """

    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        assert cfg.d_model % cfg.n_heads == 0
        assert cfg.n_heads % cfg.n_kv_heads == 0
        self.n_heads = cfg.n_heads
        self.n_kv_heads = cfg.n_kv_heads
        self.head_dim = cfg.d_model // cfg.n_heads
        self.dropout = cfg.dropout
        self.use_qk_norm = cfg.use_qk_norm

        self.wq = nn.Linear(cfg.d_model, cfg.n_heads * self.head_dim, bias=False)
        self.wk = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=False)
        self.wv = nn.Linear(cfg.d_model, cfg.n_kv_heads * self.head_dim, bias=False)
        self.wo = nn.Linear(cfg.n_heads * self.head_dim, cfg.d_model, bias=False)
        self.wo._is_residual_proj = True  # Flag for scaled residual initialization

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

        # Rotate Q and K with RoPE for the current sequence positions
        q = apply_rope(q, cos, sin)
        k = apply_rope(k, cos, sin)

        # Append to KV-cache during fast autoregressive inference (unused during training)
        if kv_cache is not None:
            past_k, past_v = kv_cache
            k = torch.cat([past_k, k], dim=2)
            v = torch.cat([past_v, v], dim=2)
            # Single-token decode attends to all cached past tokens (no causal mask needed)
            is_causal = T > 1
        else:
            is_causal = True
        new_kv = (k, v) if use_cache else None

        y = F.scaled_dot_product_attention(
            q,
            k,
            v,
            dropout_p=self.dropout if self.training else 0.0,
            is_causal=is_causal,
            enable_gqa=(self.n_kv_heads != self.n_heads),
        )
        y = y.transpose(1, 2).contiguous().view(B, T, C)
        return self.wo(y), new_kv


class SwiGLUMLP(nn.Module):
    """
    SwiGLU gated feed-forward network (pre-norm RMSNorm + SiLU gate):
      out = down_proj(SiLU(gate_proj(x)) * up_proj(x))
    """

    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.gate_proj = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.up_proj = nn.Linear(cfg.d_model, cfg.d_ff, bias=False)
        self.down_proj = nn.Linear(cfg.d_ff, cfg.d_model, bias=False)
        self.down_proj._is_residual_proj = True

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.down_proj(F.silu(self.gate_proj(x)) * self.up_proj(x))


class ModernTransformerBlock(nn.Module):
    """One modern Transformer layer: Pre-RMSNorm + GQA + Pre-RMSNorm + SwiGLU."""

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
        attn_out, new_kv = self.attn(
            self.norm1(x), cos, sin, kv_cache=kv_cache, use_cache=use_cache
        )
        x = x + attn_out
        x = x + self.mlp(self.norm2(x))
        return x, new_kv


# =============================================================================
# FULL MODERN LANGUAGE MODEL (~322.1M PARAMETERS)
# =============================================================================
class ModernTransformerLM(nn.Module):
    """
    Complete modern decoder-only Transformer:
      - Training mode (targets provided): uses activation checkpointing + checkpointed
        chunked cross-entropy so the full (B, T, 50304) FP32 logits tensor NEVER hits VRAM!
      - Inference mode (targets is None): supports KV-cache for fast token-by-token decoding.
    """

    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.token_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.blocks = nn.ModuleList([ModernTransformerBlock(cfg) for _ in range(cfg.n_layers)])
        self.final_norm = nn.RMSNorm(cfg.d_model)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        self.lm_head.weight = self.token_emb.weight  # Weight tying saves ~51.5M params!

        # Register RoPE cos/sin tables as non-trainable buffers (automatically move with .to('cuda'))
        head_dim = cfg.d_model // cfg.n_heads
        cos, sin = precompute_rope_freqs(head_dim, cfg.context_len, cfg.rope_theta)
        self.register_buffer("rope_cos", cos, persistent=False)
        self.register_buffer("rope_sin", sin, persistent=False)

        self._init_all_weights()

    def _init_all_weights(self) -> None:
        """Standard normal init (std=0.02), with residual output projections scaled by 1/sqrt(2*L)."""
        resid_std = 0.02 / math.sqrt(2 * self.cfg.n_layers)
        for module in self.modules():
            if isinstance(module, nn.Linear):
                std = resid_std if getattr(module, "_is_residual_proj", False) else 0.02
                nn.init.normal_(module.weight, mean=0.0, std=std)
            elif isinstance(module, nn.Embedding):
                nn.init.normal_(module.weight, mean=0.0, std=0.02)

    def _chunked_ce_loss(
        self, h: torch.Tensor, targets: torch.Tensor, chunk_size: int
    ) -> torch.Tensor:
        """
        Compute exact cross-entropy over sequence chunks, checkpointing each chunk during
        training so PyTorch immediately frees the (chunk, 50304) logits after each slice.
        Saves >1.5 GB of VRAM at batch=8, context=1024, vocab=50,304!
        """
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
    ) -> tuple[torch.Tensor | None, torch.Tensor | None, list[tuple[torch.Tensor, torch.Tensor]] | None]:
        B, T = idx.shape
        assert start_pos + T <= self.cfg.context_len, (
            f"Sequence length {start_pos + T} exceeds context_len {self.cfg.context_len}"
        )

        cos = self.rope_cos[:, :, start_pos : start_pos + T, :]
        sin = self.rope_sin[:, :, start_pos : start_pos + T, :]

        x = self.token_emb(idx)
        new_caches: list[tuple[torch.Tensor, torch.Tensor]] | None = [] if kv_caches is not None else None

        for i, block in enumerate(self.blocks):
            if self.cfg.use_grad_checkpoint and self.training and kv_caches is None:
                # Recompute block activations during backward instead of storing all 24 layers in VRAM
                x, _ = checkpoint(block, x, cos, sin, None, False, use_reentrant=False)
            else:
                # During inference/KV-cache decoding, bypass compiled wrappers to avoid dynamic-shape recompiles
                use_cache = kv_caches is not None
                active_block = getattr(block, "_orig_mod", block) if (not self.training and use_cache) else block
                layer_cache = kv_caches[i] if use_cache else None
                x, new_kv = active_block(x, cos, sin, kv_cache=layer_cache, use_cache=use_cache)
                if new_caches is not None and new_kv is not None:
                    new_caches.append(new_kv)

        h = self.final_norm(x)

        if targets is not None:
            loss = self._chunked_ce_loss(h, targets, chunk_size=ce_chunk_size)
            return None, loss, None

        # Inference path: compute logits for the final token (or full sequence)
        logits = self.lm_head(h)
        return logits, None, new_caches

    def num_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def compile_blocks(self) -> None:
        """
        Per-block torch.compile (reduces PyTorch dispatch overhead inside stacked layers):
        compiles ONE Transformer block graph in ~3-5s and reuses it across all 24 layers,
        instead of unrolling 24 layers + chunked CE into a single slow-to-compile giant graph!
        """
        for i in range(len(self.blocks)):
            self.blocks[i] = torch.compile(self.blocks[i])

    def clean_state_dict(self) -> dict[str, torch.Tensor]:
        """Return a state_dict stripped of any torch.compile '_orig_mod.' key prefixes."""
        return {k.replace("._orig_mod.", "."): v for k, v in self.state_dict().items()}


# =============================================================================
# STEP 2B PREFLIGHT BENCHMARK & <15 GB VRAM GUARD
# =============================================================================
def run_vram_preflight(
    mcfg: ModelConfig, tcfg: TrainConfig, use_compile: bool = False
) -> tuple[float, float]:
    """
    Run 3 dry-run training steps on synthetic tokens to measure exact peak VRAM
    and tokens/sec BEFORE launching a real multi-hour run.
    Returns (peak_vram_gb, tok_per_sec).
    """
    assert torch.cuda.is_available(), "CUDA GPU is required for Step 2 preflight!"
    device = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = True

    props = torch.cuda.get_device_properties(0)
    print("=" * 72)
    print("STEP 2B: MODERN ~322M MODEL & <15 GB VRAM PREFLIGHT GUARD")
    print("=" * 72)
    print(f"GPU             : {props.name} ({props.total_memory / (1024**3):.2f} GB total)")
    print(
        f"Architecture    : {mcfg.n_layers}L | d={mcfg.d_model} | "
        f"{mcfg.n_heads}Q/{mcfg.n_kv_heads}KV GQA | SwiGLU d_ff={mcfg.d_ff} | "
        f"ctx={mcfg.context_len} | vocab={mcfg.vocab_size:,}"
    )
    print(
        f"Memory controls : grad_ckpt={mcfg.use_grad_checkpoint} | "
        f"ce_chunk={tcfg.ce_chunk_size} | micro_batch={tcfg.micro_batch_size} | "
        f"compile={use_compile}"
    )

    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()

    raw_model = ModernTransformerLM(mcfg).to(device)
    n_params = raw_model.num_parameters()
    torch.cuda.synchronize()
    weights_gb = torch.cuda.memory_allocated() / (1024 ** 3)
    print(f"\nParameters      : {n_params:,} ({n_params / 1e6:.2f}M)")
    print(f"FP32 weights    : {weights_gb:.2f} GB in VRAM (just weights)")

    # Standard weight-decay split: decay 2D weight matrices only, never 1D norms
    decay_params = [p for p in raw_model.parameters() if p.dim() >= 2]
    nodecay_params = [p for p in raw_model.parameters() if p.dim() < 2]
    optimizer = torch.optim.AdamW(
        [
            {"params": decay_params, "weight_decay": tcfg.weight_decay},
            {"params": nodecay_params, "weight_decay": 0.0},
        ],
        lr=tcfg.max_lr,
        betas=(0.9, 0.95),
        fused=True,
    )

    if use_compile:
        raw_model.compile_blocks()
    model = raw_model

    x = torch.randint(0, mcfg.vocab_size, (tcfg.micro_batch_size, mcfg.context_len), device=device)
    y = torch.randint(0, mcfg.vocab_size, (tcfg.micro_batch_size, mcfg.context_len), device=device)

    print("\nRunning 3 dry-run BF16 forward + backward + fused AdamW steps...")
    step_times = []
    for step in range(1, 4):
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast(device_type="cuda", dtype=torch.bfloat16):
            _, loss, _ = model(x, y, ce_chunk_size=tcfg.ce_chunk_size)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(raw_model.parameters(), tcfg.grad_clip)
        optimizer.step()
        torch.cuda.synchronize()
        dt = time.perf_counter() - t0
        step_times.append(dt)
        alloc_gb = torch.cuda.memory_allocated() / (1024 ** 3)
        peak_gb = torch.cuda.max_memory_allocated() / (1024 ** 3)
        reserved_gb = torch.cuda.max_memory_reserved() / (1024 ** 3)
        print(
            f"  dry-run step {step}/3 | loss {loss.item():.3f} | {dt*1000:6.1f} ms | "
            f"alloc {alloc_gb:.2f} GB | peak {peak_gb:.2f} GB | reserved {reserved_gb:.2f} GB"
        )

    peak_gb = torch.cuda.max_memory_allocated() / (1024 ** 3)
    reserved_gb = torch.cuda.max_memory_reserved() / (1024 ** 3)
    steady_dt = step_times[-1]
    tok_per_sec = (tcfg.micro_batch_size * mcfg.context_len) / steady_dt

    print("\n" + "=" * 72)
    print(f"Steady-state speed : {tok_per_sec:,.0f} BPE tok/s (~{tok_per_sec * 4:,.0f} chars/s!)")
    print(f"PyTorch peak alloc : {peak_gb:.2f} GB (reserved pool: {reserved_gb:.2f} GB)")
    print(f"Safety ceiling     : {tcfg.max_vram_gb:.2f} GB (headless RTX 5070 Ti: 15.54 GB / 16,303 MiB)")
    if reserved_gb <= tcfg.max_vram_gb:
        print("VERDICT            : PASS -- safely under your 15 GB total GPU cap!")
    else:
        print("VERDICT            : OVER CAP -- lower --micro-batch before full training!")
    print("=" * 72)
    return peak_gb, tok_per_sec


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Step 2B <15 GB VRAM preflight benchmark")
    parser.add_argument("--micro-batch", type=int, default=8, help="Micro-batch size to test (default: 8)")
    parser.add_argument("--compile", action="store_true", help="Also benchmark with torch.compile()")
    parser.add_argument("--no-ckpt", action="store_true", help="Disable activation checkpointing to compare VRAM")
    args = parser.parse_args()

    mcfg = ModelConfig(use_grad_checkpoint=not args.no_ckpt)
    tcfg = TrainConfig(micro_batch_size=args.micro_batch)
    run_vram_preflight(mcfg, tcfg, use_compile=args.compile)
