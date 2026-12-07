"""
Tiny Transformer (10.75M) — Character-Level Decoder-Only Transformer from Scratch
===============================================================================
One self-contained PyTorch file showing all 5 stages live on TinyShakespeare:
  1. SSD -> System RAM      (loading text & turning characters into token IDs)
  2. Building the Model     (creating ~10.75M learnable weight numbers in RAM)
  3. System RAM -> GPU VRAM (copying weights onto your RTX 5070 Ti)
  4. The Training Loop      (forward -> loss -> backward gradients -> AdamW)
  5. Checkpoint & Sampling  (saving best.pt & latest.pt to SSD & generating live text)
"""

from __future__ import annotations

import math
import time
import urllib.request
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F

# =============================================================================
# EXPERIMENT KNOBS (Bump these up later to watch VRAM climb toward 14 GB!)
# =============================================================================
# Parameter Count Cheat Sheet (no magic — just matrix rows x cols added up):
#   Per Transformer block ~= 12 * D_MODEL^2:
#     - Attention : 4 * D_MODEL^2  (qkv = 3*d^2, out_proj = 1*d^2)
#     - MLP       : 8 * D_MODEL^2  (expand 4x + shrink back = 2/3 of the brain!)
#     - Norms     : 2 * D_MODEL    (norm1 + norm2)
#   Whole model  ~= N_LAYERS * 12 * D_MODEL^2 + (vocab_size + CONTEXT_LEN) * D_MODEL
#   (lm_head is weight-tied to token_emb, so it adds 0 extra parameters.)
#
#   Current baseline (D_MODEL=384, N_LAYERS=6, vocab=65, CONTEXT_LEN=256):
#     - token_emb (65 x 384)    :     24,960
#     - pos_emb   (256 x 384)   :     98,304
#     - 6 blocks  (6 x 1,770,240): 10,621,440
#     - final_norm (384)        :        384
#     - Grand Total             : 10,745,088 (~10.75M params = 41.0 MB in FP32)
#
#   Quick scaling rules of thumb:
#     - Double N_LAYERS (6 -> 12)  -> 2x params (~21M), linear scaling
#     - Double D_MODEL  (384 -> 768) -> 4x params (~42M), quadratic (d^2) scaling!
#     - N_LAYERS=24, D_MODEL=1024, 50k BPE vocab -> ~353M params (RTX 5070 Ti sweet spot)
#   Note: BATCH_SIZE & CONTEXT_LEN don't change block weight count, but heavily drive
#   activation VRAM during training!
D_MODEL = 384          # Width of each token's vector (scales params as d^2; divisible by N_HEADS)
N_HEADS = 6            # Parallel attention heads (splits D_MODEL, doesn't change param count)
N_LAYERS = 6           # Stacked Transformer blocks (scales params linearly: ~12 * d^2 per layer)
CONTEXT_LEN = 256      # Lookback window in tokens (adds CONTEXT_LEN * D_MODEL pos_emb + drives activation VRAM)
BATCH_SIZE = 64        # Parallel text windows per step (no effect on params; major driver of activation VRAM)
MAX_STEPS = 2500       # Training steps (~30-60s on RTX 5070 Ti; long enough to see real English + overfitting!)
EVAL_EVERY = 250       # Print validation loss every N steps
LEARNING_RATE = 3e-4   # Optimizer step size
DROPOUT = 0.2          # Slightly stronger dropout so the 10.7M model generalizes longer on 1.1 MB text
USE_COMPILE = True     # Fuse ops into custom Triton CUDA kernels on Linux (step 1 compiles, then flies!)
SEED = 42

DATA_PATH = Path(__file__).resolve().parent / "data" / "tiny_shakespeare.txt"
CHECKPOINT_DIR = Path(__file__).resolve().parent / "checkpoints"
BEST_CHECKPOINT_PATH = CHECKPOINT_DIR / "best.pt"
LATEST_CHECKPOINT_PATH = CHECKPOINT_DIR / "latest.pt"
TINY_SHAKESPEARE_URL = (
    "https://raw.githubusercontent.com/karpathy/char-rnn/master/data/tinyshakespeare/input.txt"
)


def vram_mb() -> float:
    """
    Return how much GPU VRAM PyTorch is actively using for live tensors right now (in MB).
    Note: nvidia-smi reports a slightly higher number because it also includes CUDA driver
    overhead and PyTorch's cached-but-reusable memory pool.
    """
    if not torch.cuda.is_available():
        return 0.0
    # GPU work runs asynchronously; wait for queued CUDA kernels to finish before measuring.
    torch.cuda.synchronize()
    return torch.cuda.memory_allocated() / (1024 ** 2)


def peak_vram_mb() -> float:
    """
    Return the highest VRAM high-water mark PyTorch hit since reset_peak_memory_stats().
    This is the number to watch so you never exceed your GPU's VRAM limit (OOM).
    """
    if not torch.cuda.is_available():
        return 0.0
    torch.cuda.synchronize()
    return torch.cuda.max_memory_allocated() / (1024 ** 2)


# --- STAGE 1: DATA & SIMPLE TOKENIZER ---
def load_text(path: Path) -> str:
    """Read raw training text from SSD (downloads TinyShakespeare once if not yet on disk)."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading TinyShakespeare to {path} ...")
        urllib.request.urlretrieve(TINY_SHAKESPEARE_URL, path)
    return path.read_text(encoding="utf-8")


class CharTokenizer:
    """
    Simplest possible tokenizer: maps 1 unique character <-> 1 integer token ID.
    Neural networks can only do math on numbers, never raw text.
    (In Step 2 we'll upgrade this to a 32k-50k subword BPE tokenizer.)
    """

    def __init__(self, text: str) -> None:
        """Scan the corpus to collect every unique character and build lookup tables."""
        self.chars = sorted(set(text))
        self.vocab_size = len(self.chars)
        self.char_to_id = {ch: i for i, ch in enumerate(self.chars)}
        self.id_to_char = {i: ch for i, ch in enumerate(self.chars)}

    def encode(self, s: str) -> list[int]:
        """Convert a human-readable string into a list of integer token IDs."""
        return [self.char_to_id[c] for c in s]

    def decode(self, ids: list[int]) -> str:
        """Convert a list of integer token IDs back into a human-readable string."""
        return "".join(self.id_to_char[i] for i in ids)


def get_batch(data_cpu: torch.Tensor, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    """
    Sample BATCH_SIZE random windows of length CONTEXT_LEN from System RAM, then copy
    only that batch over the PCIe bus into GPU VRAM.

    Returns:
        x: (BATCH_SIZE, CONTEXT_LEN) input token IDs shown to the model
        y: (BATCH_SIZE, CONTEXT_LEN) target token IDs (x shifted right by 1 character,
           teaching the model to predict the next token at every position simultaneously)
    """
    starts = torch.randint(len(data_cpu) - CONTEXT_LEN - 1, (BATCH_SIZE,))
    x = torch.stack([data_cpu[i : i + CONTEXT_LEN] for i in starts])
    y = torch.stack([data_cpu[i + 1 : i + CONTEXT_LEN + 1] for i in starts])
    return x.to(device, non_blocking=True), y.to(device, non_blocking=True)


# --- STAGE 2: THE TRANSFORMER (Weights + Matrix Math) ---
class CausalSelfAttention(nn.Module):
    """
    Multi-head causal self-attention: lets each token gather context from earlier tokens
    in the sequence, while strictly masking out future tokens ("causal").

    Intuition for Q, K, V:
      - Query (Q): what this token is looking for
      - Key   (K): what each earlier token advertises it contains
      - Value (V): the actual information passed along when a Query matches a Key
    """

    def __init__(self, d_model: int, n_heads: int, dropout: float) -> None:
        """Set up Q/K/V input projection (3*d^2 params) and output projection (1*d^2 params)."""
        super().__init__()
        assert d_model % n_heads == 0
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.dropout = dropout
        # Fused QKV projection: one big matrix multiply is faster on GPUs than three small ones
        self.qkv = nn.Linear(d_model, 3 * d_model, bias=False)
        self.out_proj = nn.Linear(d_model, d_model, bias=False)
        self.resid_drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Run causal self-attention over a batch of token embeddings.
        Shape flow: (B, T, C) -> split into (B, n_heads, T, head_dim) -> Flash/SDPA -> (B, T, C).
        """
        B, T, C = x.shape  # Batch size, Time (sequence length), Channels (d_model)
        q, k, v = self.qkv(x).chunk(3, dim=-1)
        q = q.view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        k = k.view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        v = v.view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        # PyTorch's fused FlashAttention/SDPA kernel computes softmax(Q @ K^T / sqrt(d)) @ V
        y = F.scaled_dot_product_attention(
            q, k, v,
            dropout_p=self.dropout if self.training else 0.0,
            is_causal=True,
        )
        # Stitch all attention heads back together into width C = d_model
        y = y.transpose(1, 2).contiguous().view(B, T, C)
        return self.resid_drop(self.out_proj(y))


class TransformerBlock(nn.Module):
    """
    One complete Transformer layer, combining two sub-layers:
      1. CausalSelfAttention: tokens communicate with earlier tokens across time
      2. MLP (Feed-Forward) : each token independently processes what it gathered (8*d^2 params)
    Uses Pre-RMSNorm and residual connections (x = x + ...) for stable deep training.
    """

    def __init__(self, d_model: int, n_heads: int, dropout: float) -> None:
        """Create the two RMSNorm layers, the attention sub-layer, and the 4x-wide MLP."""
        super().__init__()
        self.norm1 = nn.RMSNorm(d_model)
        self.attn = CausalSelfAttention(d_model, n_heads, dropout)
        self.norm2 = nn.RMSNorm(d_model)
        self.mlp = nn.Sequential(
            nn.Linear(d_model, 4 * d_model, bias=False),
            nn.GELU(),
            nn.Linear(4 * d_model, d_model, bias=False),
            nn.Dropout(dropout),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Normalize -> attend -> add residual, then normalize -> MLP -> add residual."""
        x = x + self.attn(self.norm1(x))
        x = x + self.mlp(self.norm2(x))
        return x


class TinyTransformerLM(nn.Module):
    """
    Complete decoder-only Transformer language model (same core blueprint as GPT / Llama):
      token IDs -> token + position embeddings -> N TransformerBlocks -> final norm -> logits
    """

    def __init__(self, vocab_size: int) -> None:
        """Allocate embedding tables, stack N_LAYERS blocks, tie output head, and init weights."""
        super().__init__()
        self.token_emb = nn.Embedding(vocab_size, D_MODEL)
        self.pos_emb = nn.Embedding(CONTEXT_LEN, D_MODEL)
        self.blocks = nn.ModuleList(
            [TransformerBlock(D_MODEL, N_HEADS, DROPOUT) for _ in range(N_LAYERS)]
        )
        self.final_norm = nn.RMSNorm(D_MODEL)
        self.lm_head = nn.Linear(D_MODEL, vocab_size, bias=False)
        self.lm_head.weight = self.token_emb.weight  # weight tying: share input/output tables
        self.apply(self._init_weights)

    @staticmethod
    def _init_weights(module: nn.Module) -> None:
        """Initialize every Linear and Embedding matrix to small random bell-curve numbers."""
        if isinstance(module, (nn.Linear, nn.Embedding)):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)

    def forward(
        self, idx: torch.Tensor, targets: torch.Tensor | None = None
    ) -> tuple[torch.Tensor, torch.Tensor | None]:
        """
        Forward pass from integer token IDs (B, T) to next-token score predictions (B, T, vocab).
        If `targets` are provided (training/eval), also computes cross-entropy loss measuring
        how surprised the model was by the true next character.
        """
        B, T = idx.shape
        pos = torch.arange(T, device=idx.device)
        x = self.token_emb(idx) + self.pos_emb(pos)
        for block in self.blocks:
            x = block(x)
        logits = self.lm_head(self.final_norm(x))
        loss = None
        if targets is not None:
            loss = F.cross_entropy(logits.view(-1, logits.size(-1)), targets.view(-1))
        return logits, loss

    @torch.no_grad()
    def generate(
        self, idx: torch.Tensor, max_new_tokens: int = 200, temperature: float = 0.8
    ) -> torch.Tensor:
        """
        Autoregressive text generation (inference mode — no gradients stored in VRAM):
        repeatedly predict scores for the next token, turn scores into probabilities with
        softmax(logits / temperature), sample 1 token, append it, and loop.
        Lower temperature = safer/more repetitive; higher temperature = more creative/chaotic.
        """
        self.eval()
        for _ in range(max_new_tokens):
            idx_cond = idx[:, -CONTEXT_LEN:]  # crop to the model's max lookback window
            with torch.amp.autocast(device_type=idx.device.type, dtype=torch.bfloat16):
                logits, _ = self(idx_cond)
            probs = F.softmax(logits[:, -1, :] / temperature, dim=-1)
            next_id = torch.multinomial(probs, num_samples=1)
            idx = torch.cat([idx, next_id], dim=1)
        self.train()
        return idx


@torch.no_grad()
def estimate_val_loss(
    model: TinyTransformerLM, val_data: torch.Tensor, device: torch.device, iters: int = 20
) -> float:
    """
    Measure average loss on held-out validation text (text the model never trains on).
    Runs in eval() + no_grad() mode so dropout is off and no extra activation memory is kept.
    If train_loss drops while val_loss rises, the model is memorizing (overfitting).
    """
    model.eval()
    losses = []
    for _ in range(iters):
        xb, yb = get_batch(val_data, device)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            _, loss = model(xb, yb)
        losses.append(loss.item())
    model.train()
    return sum(losses) / len(losses)


def main() -> None:
    """
    Orchestrate the full 5-stage lifecycle end-to-end:
      1. Load text from SSD into RAM and split 90% train / 10% validation
      2. Construct the model weights in RAM and report parameter count
      3. Move weights from RAM -> GPU VRAM and sample untrained gibberish
      4. Train for MAX_STEPS with BF16 autocast, AdamW, warmup+cosine LR, and grad clipping
      5. Save trained weights back to SSD (.pt) and sample learned Shakespeare text
    """
    torch.manual_seed(SEED)
    torch.backends.cuda.matmul.allow_tf32 = True
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    print("=" * 70)
    print("TINY TRANSFORMER (10.75M) — TINYSHAKESPEARE PRETRAINING")
    print("=" * 70)
    if device.type == "cuda":
        props = torch.cuda.get_device_properties(0)
        print(f"GPU detected : {props.name} ({props.total_memory / (1024**3):.2f} GB VRAM)")

    # --- STAGE 1: SSD -> RAM ---
    text = load_text(DATA_PATH)
    tokenizer = CharTokenizer(text)
    tokens_cpu = torch.tensor(tokenizer.encode(text), dtype=torch.long)
    split = int(0.9 * len(tokens_cpu))
    train_data, val_data = tokens_cpu[:split], tokens_cpu[split:]
    print(f"\n[Stage 1: SSD -> RAM]")
    print(f"  Loaded {DATA_PATH} ({len(text):,} chars -> {len(tokens_cpu):,} token IDs in RAM)")
    print(f"  Vocab size: {tokenizer.vocab_size} unique characters")

    # --- STAGE 2: Model in RAM ---
    model = TinyTransformerLM(tokenizer.vocab_size)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"\n[Stage 2: Model Built in System RAM]")
    print(f"  Parameters      : {n_params:,} ({n_params / 1e6:.2f}M learnable numbers)")
    print(f"  Raw FP32 weights: {(n_params * 4) / (1024**2):.1f} MB")
    print(f"  GPU VRAM before : {vram_mb():.1f} MB")

    # --- STAGE 3: RAM -> GPU VRAM ---
    raw_model = model.to(device)
    print(f"\n[Stage 3: RAM -> GPU VRAM via model.to('{device}')]")
    print(f"  GPU VRAM now    : {vram_mb():.1f} MB (just the model weights on GPU)")

    prompt = torch.tensor([tokenizer.encode("ROMEO:\n")], dtype=torch.long, device=device)
    print("\n--- Sample BEFORE training (random weights) ---")
    print(tokenizer.decode(raw_model.generate(prompt, max_new_tokens=120)[0].tolist()))

    # Optionally wrap with torch.compile() so Triton fuses ops into faster GPU kernels.
    # Keep `raw_model` around for saving clean checkpoints (no "_orig_mod." prefix) and generation.
    train_model = torch.compile(raw_model) if (USE_COMPILE and device.type == "cuda") else raw_model

    # --- STAGE 4: Training Loop in BF16 ---
    optimizer = torch.optim.AdamW(raw_model.parameters(), lr=LEARNING_RATE, weight_decay=0.1, fused=(device.type == "cuda"))
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()

    print(f"\n[Stage 4: Training Loop (BF16 + fused AdamW | torch.compile={USE_COMPILE})]")
    print(f"  Tokens per step : {BATCH_SIZE * CONTEXT_LEN:,} (batch {BATCH_SIZE} x context {CONTEXT_LEN})")
    if USE_COMPILE and device.type == "cuda":
        print("  (Step 1 will pause ~10-20s while Triton compiles custom CUDA kernels, then speed up!)")

    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    best_val_loss = float("inf")
    best_step = 0
    window_t0 = time.perf_counter()
    window_steps = 0

    for step in range(1, MAX_STEPS + 1):
        if step <= 100:
            lr = LEARNING_RATE * (step / 100)
        else:
            progress = (step - 100) / max(1, MAX_STEPS - 100)
            lr = LEARNING_RATE * 0.1 + 0.5 * (LEARNING_RATE * 0.9) * (1 + math.cos(math.pi * progress))
        for pg in optimizer.param_groups:
            pg["lr"] = lr

        xb, yb = get_batch(train_data, device)
        optimizer.zero_grad(set_to_none=True)
        with torch.amp.autocast(device_type=device.type, dtype=torch.bfloat16):
            _, loss = train_model(xb, yb)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(raw_model.parameters(), 1.0)
        optimizer.step()
        window_steps += 1

        if step == 1 or step % EVAL_EVERY == 0 or step == MAX_STEPS:
            if device.type == "cuda":
                torch.cuda.synchronize()
            dt = time.perf_counter() - window_t0
            tok_per_sec = (window_steps * BATCH_SIZE * CONTEXT_LEN) / max(dt, 1e-6)
            val_loss = estimate_val_loss(raw_model, val_data, device)

            ckpt_payload = {
                "model_state_dict": raw_model.state_dict(),
                "chars": tokenizer.chars,
                "config": {
                    "d_model": D_MODEL,
                    "n_heads": N_HEADS,
                    "n_layers": N_LAYERS,
                    "context_len": CONTEXT_LEN,
                },
                "step": step,
                "val_loss": val_loss,
            }

            saved_tag = ""
            if val_loss < best_val_loss:
                best_val_loss = val_loss
                best_step = step
                best_tmp = BEST_CHECKPOINT_PATH.with_suffix(".pt.tmp")
                torch.save(
                    {**ckpt_payload, "best_val_loss": best_val_loss, "best_step": best_step},
                    best_tmp,
                )
                best_tmp.replace(BEST_CHECKPOINT_PATH)
                saved_tag = "  <-- new best (saved)"

            latest_tmp = LATEST_CHECKPOINT_PATH.with_suffix(".pt.tmp")
            torch.save(
                {
                    **ckpt_payload,
                    "optimizer_state_dict": optimizer.state_dict(),
                    "best_val_loss": best_val_loss,
                    "best_step": best_step,
                },
                latest_tmp,
            )
            latest_tmp.replace(LATEST_CHECKPOINT_PATH)

            print(
                f"  step {step:4d}/{MAX_STEPS} | train_loss {loss.item():.3f} | "
                f"val_loss {val_loss:.3f} | {tok_per_sec:,.0f} tok/s | "
                f"peak VRAM {peak_vram_mb():.0f} MB ({peak_vram_mb()/1024:.2f} GB){saved_tag}"
            )
            # Reset window timer after eval (and after step 1's compile pause) for true steady-state tok/s
            window_t0 = time.perf_counter()
            window_steps = 0

    # --- STAGE 5: Reload Best Checkpoint & Live Sample ---
    best_ckpt = torch.load(BEST_CHECKPOINT_PATH, map_location=device, weights_only=False)
    raw_model.load_state_dict(best_ckpt["model_state_dict"])
    print(f"\n[Stage 5: Checkpoints on SSD ({CHECKPOINT_DIR}/)]")
    print(
        f"  Best   : val_loss {best_val_loss:.3f} at step {best_step} -> {BEST_CHECKPOINT_PATH} "
        f"({BEST_CHECKPOINT_PATH.stat().st_size / (1024**2):.1f} MB)"
    )
    print(
        f"  Latest : step {MAX_STEPS} (with optimizer state) -> {LATEST_CHECKPOINT_PATH} "
        f"({LATEST_CHECKPOINT_PATH.stat().st_size / (1024**2):.1f} MB)"
    )

    print("\n--- Sample AFTER training (from best validation checkpoint) ---")
    print(tokenizer.decode(raw_model.generate(prompt, max_new_tokens=400)[0].tolist()))


if __name__ == "__main__":
    main()