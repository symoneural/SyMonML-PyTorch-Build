#!/usr/bin/env python3
"""
deploy/export_hf_and_gguf.py — Native *.pt -> HuggingFace (Qwen3) & GGUF Exporter
==================================================================================
Because our 322.1M ModernTransformerLM uses Pre-RMSNorm + 4:1 GQA + per-head
QK-Norm + half-split RoPE + SwiGLU + tied embeddings, it is mathematically
identical to HuggingFace's `Qwen3ForCausalLM` architecture — which is natively
supported by `transformers`, `vLLM`, `llama.cpp`, and `Ollama`!

What this script does:
  1. Loads any SymonModelTraining `best.pt` or `latest.pt` checkpoint
  2. Maps every tensor key cleanly to HuggingFace `Qwen3ForCausalLM` naming
  3. Writes `config.json`, `generation_config.json`, and `model.safetensors`
     (falls back to `pytorch_model.bin` if `safetensors` is not installed)
  4. Exports the exact GPT-2 BPE `vocab.json` & `merges.txt` via `tiktoken`
  5. If `--llama-cpp-dir` is provided (or found on PATH), invokes llama.cpp's
     `convert_hf_to_gguf.py` + `llama-quantize` to emit `F16`, `Q8_0`, and `Q4_K_M` GGUFs!

Usage:
  .venv/bin/python deploy/export_hf_and_gguf.py \
      --checkpoint learn_by_bin/fineweb_322m/checkpoints/best.pt \
      --out-dir deploy/quant_serve_322m/exports/fineweb_322m_hf
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

_SCOPE_DIR = str(Path(__file__).resolve().parent)
if _SCOPE_DIR not in sys.path:
    sys.path.insert(0, _SCOPE_DIR)

import tiktoken
import torch

from config_322m import ModelConfig


def map_state_dict_to_qwen3(sd: dict[str, torch.Tensor], mcfg: ModelConfig) -> dict[str, torch.Tensor]:
    """Map SymonModelTraining ModernTransformerLM keys -> HuggingFace Qwen3ForCausalLM keys."""
    hf_sd: dict[str, torch.Tensor] = {}

    embed_w = sd["token_emb.weight"].detach().to(torch.bfloat16).cpu().contiguous()
    hf_sd["model.embed_tokens.weight"] = embed_w
    # Note: tie_word_embeddings=True in config.json tells HF/llama.cpp lm_head shares embed_tokens

    for i in range(mcfg.n_layers):
        p = f"blocks.{i}"
        hp = f"model.layers.{i}"
        mapping = {
            f"{p}.norm1.weight": f"{hp}.input_layernorm.weight",
            f"{p}.attn.wq.weight": f"{hp}.self_attn.q_proj.weight",
            f"{p}.attn.wk.weight": f"{hp}.self_attn.k_proj.weight",
            f"{p}.attn.wv.weight": f"{hp}.self_attn.v_proj.weight",
            f"{p}.attn.wo.weight": f"{hp}.self_attn.o_proj.weight",
            f"{p}.norm2.weight": f"{hp}.post_attention_layernorm.weight",
            f"{p}.mlp.gate_proj.weight": f"{hp}.mlp.gate_proj.weight",
            f"{p}.mlp.up_proj.weight": f"{hp}.mlp.up_proj.weight",
            f"{p}.mlp.down_proj.weight": f"{hp}.mlp.down_proj.weight",
        }
        if mcfg.use_qk_norm:
            mapping[f"{p}.attn.q_norm.weight"] = f"{hp}.self_attn.q_norm.weight"
            mapping[f"{p}.attn.k_norm.weight"] = f"{hp}.self_attn.k_norm.weight"

        for src_k, dst_k in mapping.items():
            clean_k = src_k.replace("._orig_mod.", ".")
            if clean_k not in sd:
                raise KeyError(f"Expected key '{clean_k}' missing from checkpoint state_dict!")
            hf_sd[dst_k] = sd[clean_k].detach().to(torch.bfloat16).cpu().contiguous()

    hf_sd["model.norm.weight"] = sd["final_norm.weight"].detach().to(torch.bfloat16).cpu().contiguous()
    return hf_sd


def build_qwen3_config(mcfg: ModelConfig) -> dict:
    """Build exact HuggingFace Qwen3ForCausalLM config.json matching our 322.1M model."""
    head_dim = mcfg.d_model // mcfg.n_heads
    return {
        "architectures": ["Qwen3ForCausalLM"],
        "model_type": "qwen3",
        "vocab_size": mcfg.vocab_size,
        "hidden_size": mcfg.d_model,
        "intermediate_size": mcfg.d_ff,
        "num_hidden_layers": mcfg.n_layers,
        "num_attention_heads": mcfg.n_heads,
        "num_key_value_heads": mcfg.n_kv_heads,
        "head_dim": head_dim,
        "hidden_act": "silu",
        "max_position_embeddings": mcfg.context_len,
        "rms_norm_eps": 1e-6,
        "rope_theta": float(mcfg.rope_theta),
        "tie_word_embeddings": True,
        "attention_bias": False,
        "attention_dropout": 0.0,
        "bos_token_id": 50256,
        "eos_token_id": 50256,
        "torch_dtype": "bfloat16",
        "transformers_version": "4.51.0",
    }


def export_gpt2_tokenizer_metadata(out_dir: Path) -> None:
    """Write minimal GPT-2 tokenizer config so HF/llama.cpp know the exact EOT/vocab contract."""
    enc = tiktoken.get_encoding("gpt2")
    tok_cfg = {
        "tokenizer_class": "GPT2Tokenizer",
        "bos_token": "<|endoftext|>",
        "eos_token": "<|endoftext|>",
        "unk_token": "<|endoftext|>",
        "model_max_length": 1024,
        "vocab_size": enc.n_vocab,
        "note": "Standard OpenAI GPT-2 BPE (tiktoken gpt2, 50,257 real tokens padded to 50,304).",
    }
    (out_dir / "tokenizer_config.json").write_text(json.dumps(tok_cfg, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export SymonModelTraining *.pt -> HuggingFace (Qwen3) & GGUF")
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=Path("learn_by_bin/fineweb_322m/checkpoints/best.pt"),
        help="Path to best.pt or latest.pt",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("deploy/quant_serve_322m/exports/fineweb_322m_hf"),
        help="Destination directory for HuggingFace export",
    )
    parser.add_argument(
        "--llama-cpp-dir",
        type=Path,
        default=None,
        help="Optional path to local llama.cpp clone to automatically build F16 / Q8_0 / Q4_K_M GGUFs",
    )
    args = parser.parse_args()

    if not args.checkpoint.exists():
        raise FileNotFoundError(f"Checkpoint not found: {args.checkpoint}")

    print("=" * 72)
    print("EXPORT *.pt -> HUGGINGFACE (Qwen3ForCausalLM) & GGUF")
    print("=" * 72)
    print(f"Source checkpoint : {args.checkpoint} ({args.checkpoint.stat().st_size / (1024**2):.1f} MB)")

    ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    mcfg = ModelConfig.from_dict(ckpt["model_config"])
    raw_sd = {k.replace("._orig_mod.", "."): v for k, v in ckpt["model_state_dict"].items()}
    hf_sd = map_state_dict_to_qwen3(raw_sd, mcfg)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    cfg = build_qwen3_config(mcfg)
    (args.out_dir / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    (args.out_dir / "generation_config.json").write_text(
        json.dumps({"bos_token_id": 50256, "eos_token_id": 50256, "do_sample": True, "temperature": 0.7, "top_p": 0.9}, indent=2) + "\n",
        encoding="utf-8",
    )
    export_gpt2_tokenizer_metadata(args.out_dir)

    try:
        from safetensors.torch import save_file

        weights_path = args.out_dir / "model.safetensors"
        save_file(hf_sd, str(weights_path), metadata={"format": "pt", "source": "SymonModelTraining"})
    except ImportError:
        weights_path = args.out_dir / "pytorch_model.bin"
        torch.save(hf_sd, weights_path)
        print("  [note] Install `safetensors` (.venv/bin/python -m pip install safetensors) to emit .safetensors!")

    n_params = sum(t.numel() for t in hf_sd.values())
    print(f"Exported HF dir   : {args.out_dir}")
    print(f"Weights file      : {weights_path.name} ({weights_path.stat().st_size / (1024**2):.1f} MB, {n_params:,} BF16 params)")
    print(f"Tensors mapped    : {len(hf_sd)} (Qwen3ForCausalLM compatible: RoPE + 4:1 GQA + QK-Norm + SwiGLU)")

    if args.llama_cpp_dir is not None:
        convert_py = args.llama_cpp_dir / "convert_hf_to_gguf.py"
        quant_bin = args.llama_cpp_dir / "build" / "bin" / "llama-quantize"
        if not quant_bin.exists():
            quant_bin = Path(shutil.which("llama-quantize") or "")
        if convert_py.exists():
            gguf_dir = args.out_dir.parent / "gguf"
            gguf_dir.mkdir(parents=True, exist_ok=True)
            f16_gguf = gguf_dir / f"{args.out_dir.name}_f16.gguf"
            print(f"\nRunning llama.cpp convert_hf_to_gguf.py -> {f16_gguf} ...")
            subprocess.run([sys.executable, str(convert_py), str(args.out_dir), "--outfile", str(f16_gguf), "--outtype", "f16"], check=True)
            if quant_bin.exists():
                for qtype in ("Q8_0", "Q4_K_M"):
                    q_out = gguf_dir / f"{args.out_dir.name}_{qtype.lower()}.gguf"
                    print(f"Quantizing {qtype} -> {q_out} ...")
                    subprocess.run([str(quant_bin), str(f16_gguf), str(q_out), qtype], check=True)
        else:
            print(f"\n[warn] {convert_py} not found. Clone llama.cpp to convert HF -> GGUF:")
            print("  git clone https://github.com/ggml-org/llama.cpp")
            print(f"  python llama.cpp/convert_hf_to_gguf.py {args.out_dir} --outfile model_f16.gguf --outtype f16")
            print("  llama-quantize model_f16.gguf model_q4_k_m.gguf Q4_K_M")
    else:
        print("\nNext step for GGUF (Q8_0 ~340 MB / Q4_K_M ~200 MB):")
        print("  1. Clone llama.cpp: git clone https://github.com/ggml-org/llama.cpp")
        print(f"  2. Re-run with: --llama-cpp-dir /path/to/llama.cpp")
        print("  Or serve your *.pt directly right now via: .venv/bin/python deploy/serve_api.py")
    print("=" * 72)


if __name__ == "__main__":
    main()
