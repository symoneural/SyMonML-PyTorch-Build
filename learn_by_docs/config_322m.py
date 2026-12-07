"""
Step 2 Configuration — Modern ~322M Decoder-Only Transformer for RTX 5070 Ti
============================================================================
All architecture and training hyperparameters live here as clean dataclasses so
both train.py and sample.py share the exact same checkpoint contract.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass
class ModelConfig:
    """
    Modern Llama/Qwen-style Decoder-only Transformer (~322.1M parameters):
      - RoPE (Rotary Position Embeddings) instead of learned pos_emb
      - Pre-RMSNorm + QK-Norm for rock-solid BF16 training stability
      - GQA (Grouped-Query Attention: 16 Q heads sharing 4 KV heads -> 4x smaller KV cache)
      - SwiGLU gated MLP (3 matrices: gate, up, down)
      - Tied token_emb / lm_head weights (saves ~51.5M params)

    Parameter breakdown (~322.1M total -> ~1.29 GB FP32 weights, ~5.15 GB FP32 AdamW static):
      - token_emb (50,304 x 1,024) :  51,511,296  (tied with lm_head -> 0 extra)
      - 24 blocks x 11,274,368     : 270,584,832
          * GQA attn (Q,K,V,O+norm):   2,621,568
          * SwiGLU MLP (3x1024x2816):  8,650,752
          * RMSNorms (2 x 1024)    :       2,048
      - final_norm (1,024)         :       1,024
      - Grand Total                : 322,097,152 (~322.1M)
    """

    vocab_size: int = 50_304    # GPT-2 BPE (50,257) padded to a multiple of 128 for Tensor Cores
    context_len: int = 1024     # Max sequence length in BPE tokens (~750-800 English words!)
    d_model: int = 1024         # Hidden width of each token vector
    n_layers: int = 24          # Stacked Transformer blocks
    n_heads: int = 16           # Query attention heads (head_dim = 1024 / 16 = 64)
    n_kv_heads: int = 4         # Key/Value heads (4:1 GQA -> 4x smaller inference KV cache)
    d_ff: int = 2816            # SwiGLU hidden width (~8/3 * d_model, rounded to multiple of 256)
    rope_theta: float = 10_000.0
    dropout: float = 0.0        # Modern pretraining on large datasets uses 0.0 dropout + weight decay
    use_qk_norm: bool = True    # RMSNorm on Q and K per head to prevent attention logit spikes
    use_grad_checkpoint: bool = False  # Measured optimal on headless 5070 Ti: 12.42 GB reserved @ 29.6k BPE tok/s!

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ModelConfig":
        return cls(**d)


@dataclass
class TrainConfig:
    """
    Training settings tuned for an RTX 5070 Ti (16 GB total, ~1.3 GB desktop -> <13.5 GB PyTorch cap).
    """

    data_dir: str = "learn_by_bin/tinystories_322m/data"
    checkpoint_dir: str = "learn_by_bin/tinystories_322m/checkpoints"
    log_dir: str = "learn_by_bin/tinystories_322m/runs"

    # Batching: effective batch = micro_batch_size * grad_accum_steps * context_len tokens/step
    # Example: 8 * 16 * 1024 = 131,072 tokens per optimizer update!
    micro_batch_size: int = 8
    grad_accum_steps: int = 16

    # Optimization (WSD = Warmup -> Stable -> Decay)
    max_steps: int = 4000
    warmup_steps: int = 200
    decay_steps: int = 600      # Final cosine cooldown at the end of training
    max_lr: float = 6e-4
    min_lr: float = 6e-5
    weight_decay: float = 0.1
    grad_clip: float = 1.0

    # Performance & Safety
    use_compile: bool = True
    ce_chunk_size: int = 2048   # 2048-token CE chunks (~200 MB in BF16): Tensor-Core-fast & prevents multi-GB logits spike
    max_vram_gb: float = 14.8   # Hard PyTorch VRAM guard (headless RTX 5070 Ti has 15.54 GB / 16,303 MiB free!)

    # Logging & Checkpointing
    eval_every: int = 250
    eval_iters: int = 20
    save_every: int = 500
    seed: int = 42
