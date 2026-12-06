"""
Step 1F: Load a Saved Checkpoint from SSD and Run Standalone Inference
======================================================================
Proves two things live on your RTX 5070 Ti:
  1. Training is over — the model is just a 41 MB file of weights on SSD.
  2. Inference uses a tiny fraction of training VRAM (~42 MB vs 1,639 MB)
     because there are no gradients, no AdamW states, and no saved activations.
"""

from pathlib import Path
import torch

import step1_tiny_transformer as step1

CHECKPOINT_PATH = Path("checkpoints/step1_tiny_transformer.pt")
TEMPERATURE = 0.8      # Lower (0.5) = safer/repetitive; higher (1.1) = wilder
MAX_NEW_TOKENS = 300


def main() -> None:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    # 1. SSD -> System RAM (map_location="cpu" keeps it in RAM first so we can see VRAM jump)
    print(f"Loading {CHECKPOINT_PATH} from SSD into System RAM...")
    ckpt = torch.load(CHECKPOINT_PATH, map_location="cpu", weights_only=False)
    cfg = ckpt["config"]
    chars = ckpt["chars"]
    char_to_id = {ch: i for i, ch in enumerate(chars)}
    id_to_char = {i: ch for i, ch in enumerate(chars)}

    # Match the exact shape settings stored inside the checkpoint
    step1.D_MODEL = cfg["d_model"]
    step1.N_HEADS = cfg["n_heads"]
    step1.N_LAYERS = cfg["n_layers"]
    step1.CONTEXT_LEN = cfg["context_len"]

    # 2. Rebuild empty architecture in RAM & fill it with the trained numbers
    model = step1.TinyTransformerLM(vocab_size=len(chars))
    model.load_state_dict(ckpt["model_state_dict"])
    print(f"GPU VRAM before model.to('{device}'): {step1.vram_mb():.1f} MB")

    # 3. System RAM -> GPU VRAM (inference mode: eval() turns off dropout)
    model = model.to(device).eval()
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    print(f"GPU VRAM after  model.to('{device}'): {step1.vram_mb():.1f} MB (weights only!)")
    print("\nType a prompt (e.g. 'ROMEO:' or 'KING:') or 'quit' to exit.\n")

    # 4. Interactive standalone generation loop (this is the core of an inference server)
    while True:
        try:
            prompt_text = input(">>> ")
        except (EOFError, KeyboardInterrupt):
            break
        if prompt_text.strip().lower() in {"quit", "exit"}:
            break
        if not prompt_text:
            prompt_text = "\n"

        # TinyShakespeare only knows its 65 characters — filter any unknown chars cleanly
        ids = [char_to_id[c] for c in prompt_text if c in char_to_id]
        if not ids:
            print("(None of those characters are in the 65-char vocab; try letters/punctuation.)")
            continue

        idx = torch.tensor([ids], dtype=torch.long, device=device)
        out = model.generate(idx, max_new_tokens=MAX_NEW_TOKENS, temperature=TEMPERATURE)
        generated = "".join(id_to_char[i] for i in out[0].tolist())

        print("\n" + generated)
        print(
            f"\n[Inference peak VRAM: {step1.peak_vram_mb():.1f} MB "
            f"(vs 1,639 MB during training!)]\n"
        )


if __name__ == "__main__":
    main()